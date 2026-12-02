from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("operations", "0002_bid_tender_bid_tender_vendor_purchaseorder_and_more")]

    operations = [
        migrations.RunSQL(
            """
            CREATE FUNCTION kdmc_reject_movement_change() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Posted stock movements are immutable';
            END;
            $$;
            CREATE TRIGGER kdmc_movement_append_only
                BEFORE UPDATE OR DELETE ON operations_movement
                FOR EACH ROW EXECUTE FUNCTION kdmc_reject_movement_change();
            """,
            """
            DROP TRIGGER kdmc_movement_append_only ON operations_movement;
            DROP FUNCTION kdmc_reject_movement_change();
            """,
        ),
    ]
