SELECT o.order_id,
       item.sku,
       item.quantity * item.unit_price AS line_amount,
       o.customer.address.city AS city
FROM `shop.sales.orders` AS o, UNNEST(o.items) AS item;
