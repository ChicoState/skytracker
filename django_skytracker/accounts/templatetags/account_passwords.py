from django import template
from django.contrib.auth.password_validation import MinimumLengthValidator, get_default_password_validators


register = template.Library()


@register.simple_tag
def password_minimum():
    return max(
        (validator.min_length for validator in get_default_password_validators()
         if isinstance(validator, MinimumLengthValidator)),
        default=0,
    )
