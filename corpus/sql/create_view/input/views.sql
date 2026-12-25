CREATE VIEW finance.v_invoices (invoice_no, net_amount, vat_amount) AS
SELECT i.number, i.amount_net, i.amount_net * i.vat_rate
FROM billing.invoices AS i;
