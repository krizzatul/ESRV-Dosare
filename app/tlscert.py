"""Certificat HTTPS pentru rețeaua locală: o autoritate (CA) proprie a firmei + certificatul serverului.

Certificatul CA (fără cheia lui privată) se instalează o singură dată pe calculatoarele din birou; după aceea
browserele acceptă https://dosare.esurvey.ro fără avertisment. Cheia privată a CA-ului rămâne doar pe server.
"""
import datetime as dt
import ipaddress
import socket

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .config import CONFIG, DATA_DIR, resolve_path

TLS = DATA_DIR
CA_CRT, CA_KEY = TLS / "ca.crt", TLS / "ca.key"
# singurele IP-uri pentru care CA-ul are voie să emită (NameConstraints)
CA_NETS = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12", "127.0.0.0/8")]



def _now():
    return dt.datetime.now(dt.timezone.utc)


def _key_pem(k) -> bytes:
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _lan_ips() -> list:
    """IP-urile serverului care pot intra în certificat. Unul din afara CA_NETS (IP public, 169.254.x.x al adaptorului
    iDRAC) ar face browserul să respingă tot certificatul, inclusiv pentru dosare.esurvey.ro."""
    ips = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if any(ipaddress.ip_address(info[4][0]) in n for n in CA_NETS):
                ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ips)


def ensure() -> tuple:
    """Întoarce (cert, cheie) pentru uvicorn. Le (re)creează dacă lipsesc, expiră în mai puțin de 30 de zile, nu
    conțin numele aplicației și IP-urile serverului sau nu sunt emise de CA-ul firmei (ex. vechiul certificat autosemnat din 0.1)."""
    SRV_CRT, SRV_KEY = resolve_path(CONFIG["cert_file"]), resolve_path(CONFIG["key_file"])
    TLS.mkdir(parents=True, exist_ok=True)
    if not (CA_CRT.exists() and CA_KEY.exists()):
        k = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "eSurvey GeoControl"),
                          x509.NameAttribute(NameOID.COMMON_NAME, "eSurvey GeoControl - CA intern")])
        c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(_now() - dt.timedelta(days=1))
             .not_valid_after(_now() + dt.timedelta(days=3650))
             .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
             .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
             .add_extension(x509.NameConstraints(permitted_subtrees=[x509.DNSName("esurvey.ro"), x509.DNSName("localhost"),
                                                                    *(x509.IPAddress(n) for n in CA_NETS)],
                                                excluded_subtrees=None), critical=True)
             .sign(k, hashes.SHA256()))
        CA_KEY.write_bytes(_key_pem(k))
        CA_CRT.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    need = True
    if SRV_CRT.exists() and SRV_KEY.exists():
        cur = x509.load_pem_x509_certificate(SRV_CRT.read_bytes())
        sans = cur.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        ca_now = x509.load_pem_x509_certificate(CA_CRT.read_bytes())
        ips = {str(i) for i in sans.get_values_for_type(x509.IPAddress)}
        need = (cur.not_valid_after_utc - _now()).days < 30 or CONFIG["name"] not in sans.get_values_for_type(x509.DNSName) \
            or cur.issuer != ca_now.subject or not set(_lan_ips()) <= ips
    if need:
        ca = x509.load_pem_x509_certificate(CA_CRT.read_bytes())
        ca_key = serialization.load_pem_private_key(CA_KEY.read_bytes(), None)
        k = ec.generate_private_key(ec.SECP256R1())
        alt = [x509.DNSName(CONFIG["name"]), x509.DNSName("localhost")]
        host = socket.gethostname().lower()
        if host and host.endswith(".esurvey.ro"):
            alt.append(x509.DNSName(host))
        alt += [x509.IPAddress(ipaddress.ip_address(i)) for i in _lan_ips()]
        c = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CONFIG["name"])]))
             .issuer_name(ca.subject).public_key(k.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(_now() - dt.timedelta(days=1)).not_valid_after(_now() + dt.timedelta(days=397))
             .add_extension(x509.SubjectAlternativeName(alt), critical=False)
             .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
             .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
             .sign(ca_key, hashes.SHA256()))
        SRV_KEY.write_bytes(_key_pem(k))
        SRV_CRT.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return str(SRV_CRT), str(SRV_KEY)
