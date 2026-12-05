"""Supported source languages; translation output remains Spanish."""
LANGUAGES = {'ru': 'Ruso', 'en': 'Inglés'}


def validate_language(value='ru'):
    if not isinstance(value, str) or value not in LANGUAGES:
        raise ValueError('Selecciona ruso o inglés como idioma de origen.')
    return value
