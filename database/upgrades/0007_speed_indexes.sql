-- Indexes for the lookups that add up what a shipment was billed and paid: without them every screen slows down as the years of shipments pile up.
CREATE INDEX idx_charges_shipment ON shipment_charges (shipment_id);
CREATE INDEX idx_exchanges_shipment ON cash_exchanges (shipment_id, kind);
CREATE INDEX idx_exchanges_created ON cash_exchanges (created_at);
CREATE INDEX idx_payments_created ON payments (created_at);
CREATE INDEX idx_shipments_created ON shipments (created_at);
CREATE INDEX idx_packages_shipment ON shipment_packages (shipment_id);
CREATE INDEX idx_charges_created ON shipment_charges (created_at);
