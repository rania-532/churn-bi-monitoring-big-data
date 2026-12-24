-- Couche analytique (Gold) : 2 tables + vues = KPI métier
CREATE TABLE customers_gold (
  customer_id SERIAL PRIMARY KEY, contract TEXT, tenure_months INT,
  monthly_charges NUMERIC(6,2), churned BOOLEAN);
CREATE TABLE predictions (
  id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ DEFAULT now(),
  customer_id INT, churn_proba FLOAT, at_risk BOOLEAN);
CREATE INDEX ON predictions(ts);

-- KPI 1 : taux de churn réel
CREATE VIEW v_kpi_churn_rate AS
  SELECT ROUND(100.0*AVG(churned::int),2) AS churn_rate_pct FROM customers_gold;
-- KPI 2 : clients à risque (proba >= 0.6) sur les 30 dernières minutes
CREATE VIEW v_kpi_at_risk AS
  SELECT COUNT(DISTINCT customer_id) AS at_risk_customers FROM predictions
  WHERE at_risk AND ts > now() - interval '30 minutes';
-- KPI 3 : probabilité moyenne de churn prédite
CREATE VIEW v_kpi_avg_proba AS
  SELECT ROUND(AVG(churn_proba)::numeric,3) AS avg_churn_proba FROM predictions
  WHERE ts > now() - interval '30 minutes';
-- KPI 4 + évolution temporelle des prédictions (par minute)
CREATE VIEW v_pred_timeseries AS
  SELECT date_trunc('minute', ts) AS minute, COUNT(*) AS nb_predictions,
         SUM(at_risk::int) AS nb_at_risk,
         ROUND(100.0*AVG(at_risk::int),1) AS risk_pct,
         ROUND(AVG(churn_proba)::numeric,3) AS avg_proba
  FROM predictions GROUP BY 1;
-- Analyse par segment
CREATE VIEW v_churn_by_contract AS
  SELECT contract, COUNT(*) AS clients,
         ROUND(100.0*AVG(churned::int),1) AS churn_rate_pct
  FROM customers_gold GROUP BY contract;
