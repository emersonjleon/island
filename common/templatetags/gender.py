from django import template

from common.gender import gendered as gendered_text

register = template.Library()


@register.simple_tag
def gendered(msgid: str, who: object = "", **params: object) -> str:
    """``{% gendered "Welcome back, %(name)s!" user name=user.public_name %}``.

    The text is translated in the form of address of ``who`` (a user or a gender code) and
    filled with ``params``; simple_tag escapes the result.
    """
    text = gendered_text(msgid, who)
    return text % params if params else text
