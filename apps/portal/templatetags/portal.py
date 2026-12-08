"""Iconos de línea propios del portal (SVG en línea, heredan color con currentColor)."""
from django import template
from django.utils.safestring import mark_safe

register = template.Library()

_P = {
    "rejilla": '<rect x="4" y="4" width="6.5" height="6.5" rx="2"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="2"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="2"/><circle cx="16.75" cy="16.75" r="3.25"/>',
    "inicio": '<path d="M4 11 12 4l8 7"/><path d="M6 9.5V20h12V9.5"/><path d="M10 20v-5.5h4V20"/>',
    "birrete": '<path d="M2 9.5 12 5l10 4.5-10 4.5z"/><path d="M6 11.3v4.2c0 1.4 2.7 3 6 3s6-1.6 6-3v-4.2"/><path d="M22 9.5v5"/>',
    "libro": '<path d="M4 5.5C4 4.7 4.7 4 5.5 4H11v15H5.5A1.5 1.5 0 0 1 4 17.5z"/><path d="M20 5.5c0-.8-.7-1.5-1.5-1.5H13v15h5.5c.8 0 1.5-.7 1.5-1.5z"/><path d="M7 8h1.5M15.5 8H17"/>',
    "bloques": '<rect x="3.5" y="12" width="7.5" height="7.5" rx="1.5"/><rect x="13" y="12" width="7.5" height="7.5" rx="1.5"/><path d="M8.5 4.5h7l-3.5 5.5z"/>',
    "medalla": '<circle cx="12" cy="14.5" r="5"/><path d="m8.5 10.8-3-6.8h4l2.5 5M15.5 10.8l3-6.8h-4L12 9"/><path d="m12 12.3.8 1.5 1.6.2-1.2 1.1.3 1.6-1.5-.8-1.5.8.3-1.6-1.2-1.1 1.6-.2z"/>',
    "lupa": '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5.5 5.5"/><path d="M8 10.5h5M10.5 8v5"/>',
    "archivo": '<rect x="3.5" y="4" width="17" height="5" rx="1.2"/><path d="M5 9v9.5c0 .8.7 1.5 1.5 1.5h11c.8 0 1.5-.7 1.5-1.5V9"/><path d="M10 13h4"/>',
    "revista": '<path d="M6 3.5h9l3.5 3.5v13.5H6z"/><path d="M15 3.5V7h3.5"/><path d="M9 11h6M9 14h6M9 17h3.5"/>',
    "pantalla": '<rect x="3" y="4.5" width="18" height="12" rx="1.8"/><path d="M8.5 20h7M12 16.5V20"/><path d="m10.5 8.5 3.5 2-3.5 2z"/>',
    "persona": '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20c.8-3.8 3.8-6 7.5-6s6.7 2.2 7.5 6"/>',
    "documento": '<path d="M6.5 3.5h7.5l4.5 4.5v12.5h-12z"/><path d="M14 3.5V8h4.5"/><path d="M9 12.5h6M9 16h6"/>',
    "calendario": '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/><path d="m9 14.5 2 2 4-4"/>',
    "corazon": '<path d="M12 20s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7a4.3 4.3 0 0 1 7.5 2.8C19.5 15.4 12 20 12 20z"/><path d="M8 12h2l1-2 2 4 1-2h2"/>',
    "balanza": '<path d="M12 4v16M7 20h10M5 7h14"/><path d="m5 7-2.5 6a3 3 0 0 0 5 0zM19 7l-2.5 6a3 3 0 0 0 5 0z"/>',
    "megafono": '<path d="M4 10v4h3l8 4.5V5.5L7 10z"/><path d="M7 14l1.5 5h2.5l-1.3-4.3"/><path d="M18.5 9.5a3.5 3.5 0 0 1 0 5"/>',
    "ubicacion": '<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.4"/>',
    "maletin": '<rect x="3" y="7.5" width="18" height="12" rx="2"/><path d="M9 7.5V5.8c0-.7.6-1.3 1.3-1.3h3.4c.7 0 1.3.6 1.3 1.3v1.7"/><path d="M3 12.5h18"/>',
    "arbol": '<path d="M12 21v-7"/><path d="M12 14c-4 0-6.5-2.3-6.5-5.3A6.5 6.5 0 0 1 12 3a6.5 6.5 0 0 1 6.5 5.7c0 3-2.5 5.3-6.5 5.3z"/><path d="m12 17 3-2.5"/>',
    "estrella": '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
    "telefono": '<path d="M5 4h3.5l1.7 4.3-2.2 1.4a11 11 0 0 0 6.3 6.3l1.4-2.2L20 15.5V19a1.5 1.5 0 0 1-1.6 1.5C10.6 20 4 13.4 3.5 5.6A1.5 1.5 0 0 1 5 4z"/>',
    "reloj": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
    "correo": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="m3.5 7 8.5 6.5L20.5 7"/>',
    "flecha": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "descarga": '<path d="M12 4v11M7 10.5l5 5 5-5"/><path d="M4.5 19.5h15"/>',
    "play": '<path d="M8 5.5v13l10.5-6.5z"/>',
    "buscar": '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    "cerrar": '<path d="M6 6l12 12M18 6 6 18"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h10"/>',
    "externo": '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v4.5c0 .8-.7 1.5-1.5 1.5h-11c-.8 0-1.5-.7-1.5-1.5v-11C4 6.7 4.7 6 5.5 6H10"/>',
    "facebook": '<path d="M14 8.5h2.5V5H14c-2.2 0-3.5 1.5-3.5 3.6V11H8v3.5h2.5V21H14v-6.5h2.5l.5-3.5h-3V9c0-.3.2-.5.5-.5z"/>',
    "youtube": '<rect x="2.5" y="5.5" width="19" height="13" rx="3.5"/><path d="m10 9 5 3-5 3z"/>',
    "tiktok": '<path d="M14 4v10.5a3.5 3.5 0 1 1-3.5-3.5"/><path d="M14 4c.4 2.5 2.2 4 4.5 4.2"/>',
    "whatsapp": '<path d="M4 20l1.2-3.8A8.5 8.5 0 1 1 8 19z"/><path d="M9 8.5c0 3.5 3 6.5 6.5 6.5l1-1.5-2-1-1 .8c-1-.5-2-1.5-2.5-2.5l.8-1-1-2z"/>',
    "chevron": '<path d="m9 6 6 6-6 6"/>',
    "subir": '<path d="M12 19V5M6 11l6-6 6 6"/>',
}


@register.simple_tag
def icono(nombre, clase="ic"):
    trazo = _P.get(nombre, _P["estrella"])
    return mark_safe(
        f'<svg class="{clase}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{trazo}</svg>'
    )


# Versiones rellenas (sin transparencias) para los botones laterales.
_SOLIDOS = {
    "inicio": '<path d="M12 3 2.5 11.2c-.6.5-.2 1.4.5 1.4h2V20a1 1 0 0 0 1 1h4v-5.5h4V21h4a1 1 0 0 0 1-1v-7.4h2c.7 0 1.1-.9.5-1.4z"/>',
    "revista": '<path d="M6 2.5h8.2L20 8.3V20a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.500 20V4A1.500 1.500 0 0 1 6 2.500zm7.500 1.700V9h4.800zM8 12.200v1.600h8v-1.600zm0 3.600v1.600h8v-1.600z"/>',
    "lupa": '<path d="M10.500 2.500a8 8 0 0 1 6.300 12.900l4.600 4.600a1.500 1.500 0 0 1-2.100 2.100l-4.600-4.600A8 8 0 1 1 10.500 2.500zm-1 4.500v2.500H7v2h2.500V14h2v-2.500H14v-2h-2.500V7z"/>',
    "archivo": '<path d="M3.500 3.500h17A1.500 1.500 0 0 1 22 5v3a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V5a1.500 1.500 0 0 1 1.500-1.500zM3.500 10.500h17V19a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2zM9 13v2h6v-2z"/>',
    "persona": '<circle cx="12" cy="7.500" r="5"/><path d="M2.500 21.500c.5-5 4.600-8 9.500-8s9 3 9.500 8z"/>',
    "correo": '<path d="M3.500 4.500h17A1.500 1.500 0 0 1 22 6v.4l-10 6.2L2 6.4V6a1.500 1.500 0 0 1 1.500-1.500zM2 8.700l10 6.200 10-6.2V18a1.500 1.500 0 0 1-1.500 1.500h-17A1.500 1.500 0 0 1 2 18z"/>',
    "birrete": '<path d="M12 3.500 1 8.800l11 5.300 9-4.300V16h2V8.800z"/><path d="M5.500 13v4c0 1.900 2.900 3.5 6.5 3.5s6.500-1.6 6.5-3.5v-4L12 16.100z"/>',
    "flecha": '<path d="M12.500 3.500 21 12l-8.500 8.500V15H3V9h9.500z"/>',
}


@register.simple_tag
def icono_solido(nombre, clase="ic"):
    trazo = _SOLIDOS.get(nombre)
    if trazo is None:  # íconos sin versión rellena: se usa el de línea
        return icono(nombre, clase)
    return mark_safe(
        f'<svg class="{clase} solido" viewBox="0 0 24 24" fill="currentColor" fill-rule="evenodd" '
        f'aria-hidden="true">{trazo}</svg>'
    )
