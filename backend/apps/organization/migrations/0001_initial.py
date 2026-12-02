# Preliminary migration; must be verified with Django and PostgreSQL.
import uuid
import django.db.models.deletion
from django.db import migrations, models

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name='Location', fields=[
            ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ('code', models.CharField(max_length=40, unique=True)),
            ('name', models.CharField(max_length=200)),
            ('kind', models.CharField(choices=[('CDS','Central Drug Store'),('DS','Regional Drug Store'),('UPHC','Urban Primary Health Center'),('RPHC','Rural Primary Health Center'),('HWC','Health Wellness Center')], max_length=4)),
            ('active', models.BooleanField(default=True)),
            ('parent', models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.PROTECT,related_name='children',to='organization.location')),
        ]),
        migrations.AddConstraint(model_name='location',constraint=models.CheckConstraint(condition=(models.Q(kind='CDS',parent__isnull=True)|models.Q(kind__in=['DS','UPHC','RPHC','HWC'],parent__isnull=False)),name='valid_location_root')),
        migrations.AddConstraint(model_name='location',constraint=models.UniqueConstraint(fields=['kind'],condition=models.Q(kind='CDS'),name='single_cds')),
    ]
