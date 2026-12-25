-- Chargement des données clients (référentiel société)
SET search_path = crm;
GRANT SELECT ON crm.customers TO reporting;
DROP TABLE IF EXISTS crm.customers_backup;
CREATE INDEX idx_customers_country ON crm.customers (country);
TRUNCATE TABLE crm.customers_backup;
COMMENT ON TABLE crm.customers IS 'Référentiel';

CREATE TABLE crm.customers_backup AS
SELECT c.id, c.name, c.country FROM crm.customers AS c;
