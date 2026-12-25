UPDATE billing.invoices AS i
SET amount_due = i.amount_net * (1 + r.rate),
    vat_code = r.code
FROM ref.vat_rates AS r
WHERE r.country = i.country
  AND i.status = 'DRAFT';
