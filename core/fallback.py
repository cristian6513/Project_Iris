"""
IRIS fallback — offline emergency mode

Provides basic responses when Hermes/PicoClaw is unavailable.
Handles common commands without LLM access.
"""

from __future__ import annotations

import datetime
import logging
import re
from typing import Any

from core.engine_supervisor import spoken_state

logger = logging.getLogger("iris.fallback")


_HOURS = ("doce", "una", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once")
_UNITS = (
    "", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce",
    "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno",
    "veintidós", "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete", "veintiocho",
    "veintinueve",
)
_TENS = {3: "treinta", 4: "cuarenta", 5: "cincuenta"}


def spoken_time(now: datetime.datetime) -> str:
    """The time as a person says it, in words so every voice reads it well."""
    hour, minute = now.hour, now.minute
    if minute < 30:
        words = {1: "un minuto", 15: "cuarto"}.get(minute, _UNITS[minute])
    else:
        words = "media" if minute == 30 else " y ".join(filter(None, (_TENS[minute // 10], _UNITS[minute % 10])))
    part = ("de la noche" if hour == 0 or hour >= 20 else "de la madrugada" if hour < 6
            else "de la mañana" if hour < 12 else "del mediodía" if hour == 12 else "de la tarde")
    name = _HOURS[hour % 12]
    return f"{'Es la' if name == 'una' else 'Son las'} {name}{f' y {words}' if words else ''} {part}."


class FallbackEngine:
    """Offline response engine for when the LLM is unavailable."""

    def __init__(self) -> None:
        self._commands: dict[str, Any] = {
            "hora": self._get_time,
            "qué hora es": self._get_time,
            "qué hora": self._get_time,
            "fecha": self._get_date,
            "qué fecha": self._get_date,
            "qué día es": self._get_date,
            "hola": self._greet,
            "buenos días": self._greet,
            "buenas tardes": self._greet,
            "buenas noches": self._greet,
            "cómo estás": self._status,
            "estado": self._system_status,
            "ayuda": self._help,
            "help": self._help,
        }

    def process(self, user_input: str) -> dict[str, Any]:
        """
        Process user input offline.

        Returns IRIS' JSON response format.
        """
        normalized = user_input.lower().strip()

        # Whole words only: "hora" must not match "ahora", nor "estado" "Estados Unidos".
        for trigger, handler in self._commands.items():
            if re.search(r"(?<!\w)" + re.escape(trigger) + r"(?!\w)", normalized):
                return handler()

        # Default fallback; when the engine died, what IRIS is doing about it.
        return {
            "texto_hablado": spoken_state() or (
                "Lo siento, ahora no puedo conectarme con el motor de IA. "
                "Mientras tanto puedo decirte la hora o la fecha. "
                "Si sigue así, abre Diagnóstico en IRIS OS."
            ),
            "emocion": "triste",
            "animacion_virtual": "pensar",
        }

    def _get_time(self) -> dict[str, Any]:
        return {
            "texto_hablado": spoken_time(datetime.datetime.now()),
            "emocion": "neutral",
            "animacion_virtual": "asentir",
        }

    def _get_date(self) -> dict[str, Any]:
        now = datetime.datetime.now()
        # Spanish month names
        months = [
            "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
            "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
        ]
        days = [
            "lunes", "martes", "miércoles", "jueves",
            "viernes", "sábado", "domingo",
        ]
        day_name = days[now.weekday()]
        date_str = f"{day_name}, {now.day} de {months[now.month]} de {now.year}"
        return {
            "texto_hablado": f"Hoy es {date_str}.",
            "emocion": "neutral",
            "animacion_virtual": "asentir",
        }

    def _greet(self) -> dict[str, Any]:
        now = datetime.datetime.now()
        hour = now.hour
        if hour < 12:
            greeting = "¡Buenos días!"
        elif hour < 18:
            greeting = "¡Buenas tardes!"
        else:
            greeting = "¡Buenas noches!"

        return {
            "texto_hablado": f"{greeting} Soy IRIS. Estoy en modo sin conexión, "
            "pero puedo ayudarte con información básica.",
            "emocion": "feliz",
            "animacion_virtual": "saludar_feliz",
        }

    def _status(self) -> dict[str, Any]:
        return {
            "texto_hablado": (
                "Estoy funcionando en modo sin conexión. "
                "No puedo acceder al motor de IA, pero mis funciones básicas están activas."
            ),
            "emocion": "neutral",
            "animacion_virtual": "pensar",
        }

    def _system_status(self) -> dict[str, Any]:
        # Spoken aloud (and maybe on a stream): no PC name, no technical details.
        return {
            "texto_hablado": (
                "Estoy en modo sin conexión: el motor de IA no responde. "
                "Puedes revisarlo en Diagnóstico, dentro de IRIS OS."
            ),
            "emocion": "neutral",
            "animacion_virtual": "asentir",
        }

    def _help(self) -> dict[str, Any]:
        return {
            "texto_hablado": (
                "En modo sin conexión puedo responder: "
                "la hora, la fecha, saludos, y mi estado del sistema. "
                "Para todo lo demás necesito el motor de IA; puedes revisarlo en Diagnóstico, dentro de IRIS OS."
            ),
            "emocion": "neutral",
            "animacion_virtual": "asentir",
        }
