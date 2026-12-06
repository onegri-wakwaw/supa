import uuid
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models

class UserManager(BaseUserManager):

class User(AbstractUser):

class ExternalIdentity(models.Model):

