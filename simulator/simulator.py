"""Simulateur : (1) remplit la table 'predictions' en continu, 
                (2) expose des métriques Prometheus.
Anomalie : créer le fichier /tmp/anomaly dans le conteneur (le supprimer pour revenir à la normale)."""
import os, random, math, time
import psycopg2
from psycopg2.extras import execute_values
from prometheus_client import start_http_server, Counter, Gauge, Histogram

DSN = "host=postgres dbname=lakehouse user=churn password=churn"
TICK, BATCH, RISK_THRESHOLD, FLAG = 2, 40, 0.6, "/tmp/anomaly"

# --- Métriques TECHNIQUES (Prometheus) ---
MSG_IN = Counter("kafka_messages_in_total", "Messages recus sur le topic")
LAG    = Gauge("kafka_consumer_lag", "Messages en attente (retard du consumer)")
LAT    = Histogram("prediction_latency_seconds", "Latence de scoring",
                   buckets=(.02, .05, .1, .2, .5, 1, 2))
PRED   = Counter("predictions_total", "Predictions produites")
ERR    = Counter("processing_errors_total", "Erreurs de traitement")
RISK   = Gauge("churn_risk_ratio", "Part de clients a risque (lissee)")
FRESH  = Gauge("data_freshness_seconds", "Age de la derniere donnee ecrite")
last_insert = time.time()
FRESH.set_function(lambda: time.time() - last_insert)

CONTRACT_EFFECT = {"Mensuel": 1.5, "1 an": -0.2, "2 ans": -1.2}


#MODEL
def score(c, drift=0.0):
    """Mini 'modèle' : régression logistique écrite à la main (facile à expliquer)."""
    _, contract, tenure, charges = c
    z = -1.0 + CONTRACT_EFFECT[contract] - 0.03 * tenure + 0.02 * (float(charges) - 60) \
        + drift + random.gauss(0, 0.3)
    return 1 / (1 + math.exp(-z))

def connect():
    while True:
        try:
            return psycopg2.connect(DSN)
        except psycopg2.OperationalError:
            time.sleep(2)

def seed(conn):
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM customers_gold")
    if cur.fetchone()[0] == 0:
        rows = []
        for _ in range(5000):
            contract = random.choices(list(CONTRACT_EFFECT), [55, 25, 20])[0]
            tenure, charges = random.randint(1, 72), round(random.uniform(20, 110), 2)
            p = score((0, contract, tenure, charges))
            rows.append((contract, tenure, charges, random.random() < p))
        execute_values(cur, "INSERT INTO customers_gold(contract,tenure_months,monthly_charges,churned) VALUES %s", rows)
        conn.commit()

def main():
    global last_insert
    conn = connect(); seed(conn)
    cur = conn.cursor()
    cur.execute("SELECT customer_id, contract, tenure_months, monthly_charges FROM customers_gold")
    customers = cur.fetchall()
    start_http_server(8000)
    lag, ratio = 0, 0.15
    while True:
        anomaly = os.path.exists(FLAG)
        produced = random.randint(40, 60)
        consumed = random.randint(0, 15) if anomaly else random.randint(45, 120)
        lag = max(0, lag + produced - consumed)          # lag = ce qui n'est pas encore consommé
        MSG_IN.inc(produced); LAG.set(lag)

        rows, risky = [], 0
        for c in random.sample(customers, BATCH):
            t0 = time.perf_counter()
            p = score(c, drift=1.5 if anomaly else 0.0)  # dérive des données en cas d'anomalie
            LAT.observe(time.perf_counter() - t0 + (random.uniform(.3, .9) if anomaly else random.uniform(.03, .08)))
            at_risk = p >= RISK_THRESHOLD
            risky += at_risk
            rows.append((c[0], p, at_risk))
        if anomaly and random.random() < 0.4:
            ERR.inc()
        execute_values(cur, "INSERT INTO predictions(customer_id,churn_proba,at_risk) VALUES %s", rows)
        conn.commit()
        last_insert = time.time()
        PRED.inc(BATCH)
        ratio = 0.7 * ratio + 0.3 * (risky / BATCH)
        RISK.set(ratio)
        print(f"lag={lag} risk={ratio:.2f} anomaly={anomaly}")
        time.sleep(TICK)

main()
