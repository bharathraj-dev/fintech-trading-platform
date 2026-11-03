-- Northstar Trading Platform Initial Database Setup & Seed
-- This script prepares the PostgreSQL instance with required extensions and optional bootstrap records.

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Initial Instruments
INSERT INTO instruments (id, symbol, base_asset, quote_asset, price_increment, quantity_increment, minimum_order_quantity, maximum_order_quantity, status, created_at, updated_at)
VALUES
    ('b92f9efb-0fa7-570d-a7ee-58675a89fcc1', 'BTC-USD', 'BTC', 'USD', 0.01000000, 0.00010000, 0.00010000, 10.00000000, 'active', NOW(), NOW()),
    ('918f41db-9f68-54d2-b7e0-6ee1f341061d', 'ETH-USD', 'ETH', 'USD', 0.01000000, 0.00100000, 0.00100000, 100.00000000, 'active', NOW(), NOW()),
    ('3ac20b50-15bd-5ae7-84ca-a5a83a1700da', 'AAPL-USD', 'AAPL', 'USD', 0.01000000, 0.01000000, 0.01000000, 1000.00000000, 'active', NOW(), NOW())
ON CONFLICT (id) DO NOTHING;

-- Initial Risk Policies
INSERT INTO risk_policies (id, symbol, max_position_size, max_order_size, max_leverage, max_concentration_pct, maintenance_margin_pct, created_at, updated_at)
VALUES
    ('b92f9efb-0fa7-570d-a7ee-58675a89fcc1', 'BTC-USD', 20.00000000, 5.00000000, 5.0, 0.5000, 0.1000, NOW(), NOW()),
    ('918f41db-9f68-54d2-b7e0-6ee1f341061d', 'ETH-USD', 200.00000000, 50.00000000, 5.0, 0.5000, 0.1000, NOW(), NOW()),
    ('3ac20b50-15bd-5ae7-84ca-a5a83a1700da', 'AAPL-USD', 2000.00000000, 500.00000000, 2.0, 0.3000, 0.2500, NOW(), NOW())
ON CONFLICT (id) DO NOTHING;
