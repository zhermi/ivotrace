CREATE TABLE core.accounts (
  id INTEGER,
  balance NUMERIC(14, 2),
  opened_on DATE
);

CREATE VIEW core.v_accounts AS
SELECT * FROM core.accounts WHERE balance > 0;
