"""Live clock for KChat, independent of model knowledge and web search indexes."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_ZONE = 'Europe/Paris'
DAYS = ('lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche')


def snapshot(zone=DEFAULT_ZONE, now=None):
    if not isinstance(zone, str) or len(zone) > 80:
        raise ValueError('Fuseau horaire invalide.')
    try:
        tz = ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError('Fuseau inconnu. Utilise un nom IANA, par exemple Europe/Paris.')
    utc = now or datetime.now(timezone.utc)
    if utc.tzinfo is None:
        raise ValueError('Horodatage sans fuseau.')
    local = utc.astimezone(tz)
    return {
        'source': 'horloge système du serveur',
        'timezone': zone,
        'iso': local.isoformat(timespec='seconds'),
        'date': local.date().isoformat(),
        'time': local.strftime('%H:%M:%S'),
        'weekday': DAYS[local.weekday()],
        'utc_offset': local.strftime('%z'),
        'utc': utc.astimezone(timezone.utc).isoformat(timespec='seconds'),
    }


def read(args, native):
    return snapshot(args.get('timezone') or DEFAULT_ZONE)


def context():
    s = snapshot()
    return (
        f"\n\nHORLOGE FIABLE POUR CE TOUR : {s['weekday']} {s['date']}, {s['time']}, "
        f"fuseau {s['timezone']} (UTC{s['utc_offset']}). Cette date provient du serveur, "
        "pas de tes connaissances ni d'une page web. Aujourd'hui et ce soir se réfèrent à cette date "
        "dans ce fuseau, sauf localisation explicitement indiquée par l'utilisateur. "
        "Pour une heure actualisée pendant le travail, utilise kchat_current_time ; "
        "il remplace l'usage de terminal/date dans cette interface."
    )
