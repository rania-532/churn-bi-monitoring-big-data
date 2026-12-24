# TP – BI & Monitoring du churn (Superset + Grafana)

## 1. Idée en une phrase
Un **simulateur** écrit en continu des prédictions de churn dans une base (« couche Gold » du Lakehouse) et expose des **métriques techniques**.
**Superset** lit la base → indicateurs **métier**. **Grafana** lit Prometheus → indicateurs **techniques** + **alerte**.

```
simulator.py ──INSERT──► PostgreSQL (Gold) ──► Superset   (KPI métier : "combien de clients vont partir ?")
     │
     └──/metrics──► Prometheus ──► Grafana + alerte   (santé du système : "le pipeline va-t-il bien ?")
```

## 2. Lancer (Docker Desktop requis)
```bash
cd churn-bi-monitoring
docker compose up -d --build        # 1ère fois : 3-5 min (Superset est lourd)
docker compose logs -f simulator    # doit afficher: lag=.. risk=.. anomaly=False
```
| Outil | URL | Login |
|---|---|---|
| Grafana | http://localhost:3000 | admin / admin |
| Superset | http://localhost:8088 | admin / admin |
| Prometheus | http://localhost:9090 | – |

Arrêter : `docker compose down` (ajouter `-v` pour tout remettre à zéro).

## 3. Comprendre le code (5 fichiers seulement)
| Fichier | Rôle |
|---|---|
| `db/init.sql` | Crée 2 tables (`customers_gold`, `predictions`) et les **vues = KPI métier** |
| `simulator/simulator.py` | `score()` = mini-modèle logistique ; boucle toutes les 2 s : lag Kafka simulé, 40 prédictions insérées, métriques Prometheus |
| `prometheus/prometheus.yml` | Lit `/metrics` du simulateur toutes les 5 s |
| `grafana/provisioning/…` | Datasource, dashboard `monitoring.json` et **règle d'alerte** `rules.yml` (chargés automatiquement) |
| `docker-compose.yml` | Démarre les 5 services |

**Anomalie** : le simulateur teste si le fichier `/tmp/anomaly` existe. Si oui : (a) le consumer Kafka ralentit → le **lag** monte, (b) la latence augmente, (c) les données dérivent → plus de clients « à risque ».

## 4. KPI métier (Superset) – source : vues de `db/init.sql`
| KPI | Calcul | Vue |
|---|---|---|
| Taux de churn | clients partis / total × 100 | `v_kpi_churn_rate` |
| Clients à risque | clients distincts avec proba ≥ 0,6 (30 dernières min) | `v_kpi_at_risk` |
| Proba moyenne de churn | moyenne de `churn_proba` (30 min) | `v_kpi_avg_proba` |
| % de clients à risque / minute | à risque / prédictions | `v_pred_timeseries` |
| Évolution des prédictions | prédictions par minute | `v_pred_timeseries` |
| Churn par contrat | taux par type de contrat | `v_churn_by_contract` |

## 5. Construire le dashboard Superset (≈10 min)
1. **Settings → Database Connections → + Database → PostgreSQL**, URI : `postgresql+psycopg2://churn:churn@postgres:5432/lakehouse` → Connect.
2. **Datasets → + Dataset** : ajouter les 5 vues `v_*` (schema `public`).
3. **Charts → + Chart** (un par visualisation) :
   - *Big Number* sur `v_kpi_churn_rate` (métrique `MAX(churn_rate_pct)`)
   - *Big Number* sur `v_kpi_at_risk` (`MAX(at_risk_customers)`)
   - *Big Number* sur `v_kpi_avg_proba` (`MAX(avg_churn_proba)`)
   - *Time-series Line* sur `v_pred_timeseries` : x = `minute`, métriques `MAX(nb_predictions)` et `MAX(nb_at_risk)`
   - *Time-series Line* sur `v_pred_timeseries` : `MAX(risk_pct)` (% à risque)
   - *Bar Chart* sur `v_churn_by_contract` : x = `contract`, métrique `MAX(churn_rate_pct)`
4. **Dashboards → + Dashboard** : glisser les 6 charts, puis ⋯ → **Set auto-refresh interval → 10 s**. Enregistrer.

Questions décisionnelles : *Quel contrat perd le plus de clients ? Combien de clients appeler aujourd'hui ? Le risque monte-t-il ?*

## 6. Monitoring Grafana
Dashboard **Churn → Churn - Monitoring technique** (rafraîchi toutes les 5 s) :
débit (msg/s), **consumer lag**, latence p95, erreurs/s, fraîcheur des données, part de clients à risque, prédictions/s.

**Métier vs technique** : Superset répond à « *que se passe-t-il chez les clients ?* » (décision business, données historisées).
Grafana répond à « *le système fonctionne-t-il ?* » (exploitation, temps réel, alertes).
Le « % à risque » est un pont : il peut signaler une dérive du modèle.

## 7. Règle d'alerte et seuil
**`consumer_lag > 500` pendant 30 s** (évaluée toutes les 10 s).
Pourquoi 500 ? Débit ≈ 25 msg/s ⇒ 500 messages ≈ **20 s de retard**. En fonctionnement normal le lag reste < 100 ; au-delà de 20 s les scores ne sont plus « temps réel » pour les équipes de rétention. Le délai de 30 s évite les fausses alertes sur un pic isolé.
Seuil complémentaire (visuel, jauge) : part à risque > 30 % (≈ 2 × la normale de ~15 %).

## 8. Démonstration devant la prof (≈5 min)
1. `docker compose ps` → 5 services *Up*.
2. **Superset** : montrer le dashboard, les 3 Big Numbers et la courbe qui bouge.
3. **Grafana** → dashboard monitoring : lag ≈ 0, tout est vert. *Alerting → Alert rules* : la règle est **Normal**.
4. Déclencher l'anomalie :
   ```bash
   docker compose exec simulator touch /tmp/anomaly
   ```
5. Observer (≈1 min) : le lag grimpe au-delà de la ligne rouge (500), la latence monte, la jauge « % à risque » passe au rouge, la règle passe **Pending → Firing**. Côté Superset (refresh 10 s) : le % à risque augmente.
6. Retour à la normale :
   ```bash
   docker compose exec simulator rm -f /tmp/anomaly
   ```
   Le lag redescend en ~2 min, l'alerte repasse à **Normal**.
7. Faire une **capture d'écran** de chaque étape (livrable « démonstration des alertes »).

## 9. Dépannage
- Superset : attendre ~1 min après `up`, puis recharger. Logs : `docker compose logs superset`.
- Grafana n'affiche rien : Prometheus → http://localhost:9090/targets doit montrer `churn-simulator` **UP**.
- Si la règle ne se charge pas (version de Grafana) : *Alerting → Alert rules → New* : requête `kafka_consumer_lag`, condition *IS ABOVE 500*, pending 30 s.
- Port occupé : changer la partie gauche du mapping dans `docker-compose.yml`.

## 10. Limites (analyse critique)
Données et Kafka **simulés** (en production : kafka-exporter + table Gold lue depuis Delta Lake/Trino) ; modèle volontairement simple ; seuils empiriques à calibrer sur l'historique ; une seule alerte provisionnée, pas de notification (email/Slack) configurée.
