-- BestinBrands: trip transit flow for warehouse TWH
--   Pick (Stock -> Dispatch) -> Load to Vehicle (Dispatch -> In Transit, at Start Trip)
--   -> Delivery Orders (In Transit -> Customers, at Delivered)
--
-- Creates: locations TWH/Dispatch (internal) and TWH/In Transit (transit, company set),
--          operation type "Load to Vehicle" (TWH/LOAD/ sequence),
--          route "TWH: Pick > Dispatch > Transit > Customer" with 3 pull rules on TWH.
-- New records copy an existing TWH record of the same kind (Output location, Pack operation type and
-- its sequence, TWH delivery route and pull rule) so every column Odoo fills gets a valid value.
-- Safe to run twice: does nothing when TWH/In Transit already exists.
-- Run in one transaction, then restart / upgrade isl_bib_sales so caches are reloaded:
--   psql -d <db> -v ON_ERROR_STOP=1 -1 -f bib_twh_transit_route.sql

DO $$
DECLARE
    wh          stock_warehouse%ROWTYPE;
    view_path   varchar;
    dispatch_id integer;
    transit_id  integer;
    seq_id      integer;
    load_id     integer;
    new_route   integer;
    customer_id integer;
    tmpl_rule   integer;
BEGIN
    SELECT * INTO wh FROM stock_warehouse WHERE code = 'TWH';
    IF wh.id IS NULL THEN
        RAISE EXCEPTION 'Warehouse TWH not found';
    END IF;
    IF EXISTS (SELECT 1 FROM stock_location WHERE complete_name = 'TWH/In Transit') THEN
        RAISE NOTICE 'TWH/In Transit already exists: nothing done';
        RETURN;
    END IF;
    SELECT parent_path INTO view_path FROM stock_location WHERE id = wh.view_location_id;
    SELECT location_dest_id INTO customer_id FROM stock_rule
     WHERE route_id = wh.delivery_route_id AND action = 'pull' ORDER BY id LIMIT 1;
    SELECT id INTO tmpl_rule FROM stock_rule
     WHERE route_id = wh.delivery_route_id AND action = 'pull' ORDER BY id LIMIT 1;

    -- Locations (copy of TWH/Output) -------------------------------------------------------
    dispatch_id := nextval('stock_location_id_seq');
    INSERT INTO stock_location
    SELECT (jsonb_populate_record(NULL::stock_location, to_jsonb(l) || jsonb_build_object(
        'id', dispatch_id, 'name', 'Dispatch', 'complete_name', 'TWH/Dispatch',
        'location_id', wh.view_location_id, 'parent_path', view_path || dispatch_id || '/',
        'usage', 'internal', 'barcode', 'TWHDISPATCH', 'warehouse_id', wh.id, 'active', true,
        'create_date', now() AT TIME ZONE 'UTC', 'write_date', now() AT TIME ZONE 'UTC'))).*
      FROM stock_location l WHERE l.id = wh.wh_output_stock_loc_id;

    transit_id := nextval('stock_location_id_seq');
    INSERT INTO stock_location
    SELECT (jsonb_populate_record(NULL::stock_location, to_jsonb(l) || jsonb_build_object(
        'id', transit_id, 'name', 'In Transit', 'complete_name', 'TWH/In Transit',
        'location_id', wh.view_location_id, 'parent_path', view_path || transit_id || '/',
        'usage', 'transit', 'company_id', wh.company_id, 'barcode', 'TWHTRANSIT',
        'warehouse_id', wh.id, 'active', true,
        'create_date', now() AT TIME ZONE 'UTC', 'write_date', now() AT TIME ZONE 'UTC'))).*
      FROM stock_location l WHERE l.id = wh.wh_output_stock_loc_id;

    -- Sequence TWH/LOAD/ (copy of the Pack sequence) + its PostgreSQL sequence ----------------
    seq_id := nextval('ir_sequence_id_seq');
    INSERT INTO ir_sequence
    SELECT (jsonb_populate_record(NULL::ir_sequence, to_jsonb(s) || jsonb_build_object(
        'id', seq_id, 'name', 'Tongi Warehouse Sequence load to vehicle', 'prefix', 'TWH/LOAD/',
        'number_next', 1, 'implementation', 'standard',
        'create_date', now() AT TIME ZONE 'UTC', 'write_date', now() AT TIME ZONE 'UTC'))).*
      FROM ir_sequence s
     WHERE s.id = (SELECT sequence_id FROM stock_picking_type WHERE id = wh.pack_type_id);
    EXECUTE format('CREATE SEQUENCE IF NOT EXISTS ir_sequence_%s INCREMENT BY 1 START WITH 1',
                   lpad(seq_id::text, 3, '0'));

    -- Operation type "Load to Vehicle" (copy of Pack) ---------------------------------------
    load_id := nextval('stock_picking_type_id_seq');
    INSERT INTO stock_picking_type
    SELECT (jsonb_populate_record(NULL::stock_picking_type, to_jsonb(t) || jsonb_build_object(
        'id', load_id, 'name', jsonb_build_object('en_US', 'Load to Vehicle'),
        'sequence_code', 'LOAD', 'sequence_id', seq_id, 'code', 'internal', 'barcode', 'TWHLOAD',
        'default_location_src_id', dispatch_id, 'default_location_dest_id', transit_id,
        'return_picking_type_id', NULL, 'active', true,
        'create_date', now() AT TIME ZONE 'UTC', 'write_date', now() AT TIME ZONE 'UTC'))).*
      FROM stock_picking_type t WHERE t.id = wh.pack_type_id;

    -- Route on TWH, before the warehouse delivery route ------------------------------------
    new_route := nextval('stock_route_id_seq');
    INSERT INTO stock_route
    SELECT (jsonb_populate_record(NULL::stock_route, to_jsonb(r) || jsonb_build_object(
        'id', new_route, 'name', jsonb_build_object('en_US', 'TWH: Pick > Dispatch > Transit > Customer'),
        'sequence', 5, 'warehouse_selectable', true, 'product_selectable', false,
        'product_categ_selectable', true, 'active', true,
        'create_date', now() AT TIME ZONE 'UTC', 'write_date', now() AT TIME ZONE 'UTC'))).*
      FROM stock_route r WHERE r.id = wh.delivery_route_id;
    INSERT INTO stock_route_warehouse (route_id, warehouse_id) VALUES (new_route, wh.id);

    -- 3 pull rules (copy of the TWH delivery pull rule), destination taken from the rule ---------
    INSERT INTO stock_rule
    SELECT (jsonb_populate_record(NULL::stock_rule, to_jsonb(r) || jsonb_build_object(
        'id', nextval('stock_rule_id_seq'), 'route_id', new_route, 'sequence', v.seq,
        'name', jsonb_build_object('en_US', v.name), 'action', 'pull',
        'location_src_id', v.src, 'location_dest_id', v.dest, 'picking_type_id', v.ptype,
        'procure_method', v.method, 'location_dest_from_rule', true, 'warehouse_id', wh.id,
        'active', true, 'create_date', now() AT TIME ZONE 'UTC', 'write_date', now() AT TIME ZONE 'UTC'))).*
      FROM stock_rule r,
           (VALUES (10, 'TWH: In Transit → Customers', transit_id, customer_id, wh.out_type_id, 'make_to_order'),
                   (20, 'TWH: Dispatch → In Transit', dispatch_id, transit_id, load_id, 'make_to_order'),
                   (30, 'TWH: Stock → Dispatch', wh.lot_stock_id, dispatch_id, wh.pick_type_id, 'make_to_stock')
           ) AS v(seq, name, src, dest, ptype, method)
     WHERE r.id = tmpl_rule;

    RAISE NOTICE 'Created Dispatch %, In Transit %, Load to Vehicle %, route %', dispatch_id, transit_id, load_id, new_route;
END $$;
