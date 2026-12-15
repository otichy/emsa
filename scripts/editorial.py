"""User-requested updates applied to the recovered public content."""
import re

DEPARTMENT_NAME = "Oddělení anglického jazyka"
DEPARTMENT_URL = "https://oajd.ff.cuni.cz/"
OLD_DEPARTMENT = re.compile(r"\b(?P<unit>ústav(?:em|u|e)?)\s+anglického\s+jazyka\s+a\s+didaktiky\b", re.IGNORECASE)
OLD_DEPARTMENT_URL = re.compile(r"https?://(?:www\.)?uajd\.ff\.cuni\.cz(?:/(?:en|cs))?/?(?=$|[\s\"'<>),;])", re.IGNORECASE)


def update_department(text):
    def replacement(match):
        unit = match["unit"]
        name = ("oddělením" if unit.lower().endswith("em") else "oddělení") + " anglického jazyka"
        if match[0].isupper():
            return name.upper()
        return name[0].upper() + name[1:] if unit[0].isupper() else name

    text = OLD_DEPARTMENT.sub(replacement, text)
    # Institutional home-page links change; deep publication/person URLs retain
    # their original destinations rather than turning into unrelated home pages.
    return OLD_DEPARTMENT_URL.sub(DEPARTMENT_URL, text)
