CREATE TABLE analytics.latest_customer_event AS
SELECT e.customer_id,
       e.payload:device.os::string AS device_os,
       e.event_ts
FROM raw.events AS e
QUALIFY ROW_NUMBER() OVER (PARTITION BY e.customer_id ORDER BY e.event_ts DESC) = 1;
