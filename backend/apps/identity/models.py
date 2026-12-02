import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.contrib.auth.password_validation import validate_password
from django.db import models


class EmployeeManager(BaseUserManager):
    def create_user(self, employee_code, password=None):
        employee_code = self.model.normalize_username(employee_code).strip()
        if not employee_code:
            raise ValueError("Employee code is required.")
        employee = self.model(employee_code=employee_code)
        if password is not None:
            validate_password(password, employee)
        employee.set_password(password)
        employee.full_clean()
        employee.save(using=self._db)
        return employee


class Employee(AbstractBaseUser):
    """AUTH-001: individual credentials and a stable server-side actor ID."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee_code = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField(default=True)

    USERNAME_FIELD = "employee_code"
    objects = EmployeeManager()


class Position(models.TextChoices):
    CDS = "cds", "CDS Store Pharmacist"
    DS = "ds", "Regional Store Pharmacist"
    PHARMACIST = "pharmacist", "Pharmacy In-Charge"
    CHIEF = "chief", "Chief Pharmacy Officer"
    MO = "mo", "Medical Officer"
    MOH = "moh", "Medical Officer of Health"
    DEPUTY = "deputy", "Deputy Commissioner"
    JOINT = "joint", "Joint Commissioner"
    COMMISSIONER = "commissioner", "Commissioner"
    ADMIN = "admin", "System Administrator"
    AUDITOR = "auditor", "Auditor"
    VENDOR = "vendor", "Demo Vendor"


class Posting(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="postings")
    location = models.ForeignKey("organization.Location", on_delete=models.PROTECT)
    position = models.CharField(max_length=16, choices=Position)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("employee", "location", "position"), name="unique_employee_posting",
            ),
        ]


class LoginWindow(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)


class SessionEvent(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT)
    action = models.CharField(max_length=16)
    added_at = models.DateTimeField(auto_now_add=True)
