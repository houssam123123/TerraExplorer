"""Tableau de bord TerraExplorer V2 pour le paquet Visuel, avec AWS CLI v2.

À placer à côté de config.aws.active.json. Dans PowerShell, exécuter
aws login --profile terra-lecture
puis python DashboardAWS.py. Région à saisir si nécessaire : eu-north-1.
Utiliser une identité IAM de lecture dédiée. Pour IAM Identity Center, utiliser
aws sso login avec le profil SSO existant et passer --profil NOM à ce programme.
Le lanceur ne crée aucun utilisateur, ne reçoit aucune clé en argument et
ne modifie ni la configuration du projet, ni son historique, ni ses ports série.
"""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import webbrowser

ROOT = Path(__file__).resolve().parent
PORT = 8765
URL = f"http://127.0.0.1:{PORT}/"
REGION, TABLE, ROBOT = "eu-north-1", "TerraExplorerEvents", "rover-01"


class Probleme(Exception):
    pass


def trouver_cli():
    # Ne pas charger un exécutable placé dans le répertoire du projet.
    nom = "aws.exe" if os.name == "nt" else "aws"
    for rep in os.environ.get("PATH", "").split(os.pathsep):
        dossier = Path(rep.strip('"'))
        if not dossier.is_absolute() or dossier.resolve() in (ROOT, Path.cwd().resolve()):
            continue
        candidat = dossier / nom
        if candidat.is_file() and os.access(candidat, os.X_OK):
            return str(candidat)
    raise Probleme("AWS CLI v2 introuvable. Installe AWS CLI v2 puis rouvre PowerShell.")


def appel(cli, profil, *arguments):
    cmd = [cli, *arguments, "--profile", profil, "--region", REGION,
           "--no-cli-pager", "--output", "json", "--cli-connect-timeout", "4",
           "--cli-read-timeout", "8"]
    env = dict(os.environ, AWS_MAX_ATTEMPTS="2", AWS_CLI_AUTO_PROMPT="off",
               AWS_EC2_METADATA_DISABLED="true", AWS_IGNORE_CONFIGURED_ENDPOINT_URLS="true",
               AWS_CLI_OUTPUT_ENCODING="UTF-8")
    try:
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=32, env=env, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        raise Probleme("AWS CLI indisponible ou délai dépassé. Vérifie la connexion.") from None
    if r.returncode:
        err = r.stderr.decode("utf-8", "replace").lower()
        if "accessdenied" in err or "not authorized" in err:
            raise Probleme("Accès refusé. Vérifie dynamodb:Query sur TerraExplorerEvents pour rover-01.")
        if "resourcenotfound" in err:
            raise Probleme("Table introuvable. Vérifie le compte et la région Europe (Stockholm).")
        if any(s in err for s in ("connect to the endpoint", "timed out", "ssl validation")):
            raise Probleme("Connexion réseau ou TLS impossible. Vérifie Internet et l'heure du PC.")
        if "sso" in err:
            raise Probleme("Vérifie ton profil SSO et relance aws sso login --profile " + profil)
        if any(s in err for s in ("login", "profile", "credential", "expired", "token", "session")):
            raise Probleme("Profil absent ou session expirée. Exécute aws login --profile " + profil)
        raise Probleme("Échec de la commande AWS. Vérifie aws --version et le profil de lecture.")
    try:
        return json.loads(r.stdout)
    except (ValueError, UnicodeError):
        raise Probleme("Réponse AWS illisible. Vérifie l'installation d'AWS CLI v2.") from None


def valeur(attr):
    # Attributs DynamoDB des événements TerraExplorer, y compris les cartes imbriquées.
    typ, val = next(iter(attr.items()))
    if typ == "M":
        return {k: valeur(v) for k, v in val.items()}
    if typ == "L":
        return [valeur(v) for v in val]
    if typ == "N":
        return Decimal(val)
    if typ in ("S", "BOOL"):
        return val
    if typ == "NULL":
        return None
    raise Probleme("Un événement présente un type inattendu dans DynamoDB.")


def preparer_lecture(cli, profil, dossier):
    requete = {"TableName": TABLE, "KeyConditionExpression": "robot_id = :robot",
               "ExpressionAttributeValues": {":robot": {"S": ROBOT}},
               "ScanIndexForward": False, "ConsistentRead": False, "Limit": 50}
    fichier = dossier / "query.json"
    fichier.write_text(json.dumps(requete), encoding="ascii")

    def lire():
        try:
            resultat = appel(cli, profil, "dynamodb", "query", "--no-paginate",
                             "--cli-input-json", "file://" + str(fichier))
            lignes = [{k: valeur(v) for k, v in item.items()}
                      for item in reversed(resultat["Items"])]
            if any(item.get("robot_id") != ROBOT for item in lignes):
                raise Probleme("Réponse pour un autre rover. Lecture arrêtée.")
            return lignes
        except Probleme as erreur:
            print("Lecture AWS impossible.", erreur, flush=True)
            raise
    return lire


def lancer():
    p = argparse.ArgumentParser(description="TerraExplorer, lecture DynamoDB sur 127.0.0.1:8765.")
    p.add_argument("--profil", default="terra-lecture", help="Profil AWS de lecture déjà connecté")
    args = p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", args.profil):
        p.error("Nom de profil invalide.")
    config = ROOT / "config.aws.active.json"
    if not config.is_file() or not (ROOT / "pc/dashboard.py").is_file():
        raise Probleme("Place DashboardAWS.py à côté de config.aws.active.json et du dossier pc.")
    sys.path.insert(0, str(ROOT / "pc"))
    import dashboard as web
    cfg = web.load_config(config)
    aws = cfg["aws"]
    if not aws["enabled"] or (aws["region"], aws["table"], cfg["robot_id"]) != (REGION, TABLE, ROBOT):
        raise Probleme("Configuration inattendue. Vérifie AWS actif, eu-north-1, TerraExplorerEvents et rover-01.")
    cli = trouver_cli()
    with TemporaryDirectory(prefix="terra-view-") as tmp:
        dossier = Path(tmp)
        # Adapter le libellé sur une copie temporaire. Aucun changement dans cloud/public.
        public = dossier / "public"
        public.mkdir()
        for nom in ("index.html", "styles.css", "app.js", "session-model.js"):
            shutil.copyfile(web.ASSETS / nom, public / nom)
        js = public / "app.js"
        js.write_text(js.read_text(encoding="utf-8").replace("AWS · lecture IAM", "AWS DynamoDB · lecture IAM"), encoding="utf-8")
        web.ASSETS = public
        lire = preparer_lecture(cli, args.profil, dossier)
        cache = web.Cache(lire, "aws", ROBOT, interval=60)
        try:
            serveur = web.ThreadingHTTPServer(("127.0.0.1", PORT), web.make_handler(cache, PORT))
        except OSError:
            raise Probleme("Port 8765 indisponible. Arrête uniquement l'ancien dashboard avec Ctrl+C puis réessaie.") from None
        with serveur:
            identite = appel(cli, args.profil, "sts", "get-caller-identity")
            if not identite.get("Arn") or identite["Arn"].endswith(":root"):
                raise Probleme("Utilise un profil IAM de lecture dédié. Le compte racine est refusé.")
            bilan = json.loads(cache.get())
            if bilan["error"]:
                raise Probleme("Le dashboard ne démarre pas sans lecture DynamoDB réussie.")
            lignes = bilan["records"]
            scans = sum(1 for x in lignes if x.get("event", {}).get("kind") == "scan")
            print(f"Lecture DynamoDB réussie. {len(lignes)} événement(s), dont {scans} balayage(s).")
            if not lignes:
                print("Aucun événement pour rover-01. Vérifie le compte et la publication MQTT.")
            elif not scans:
                print("Aucun balayage dans les derniers événements. Vérifie la publication des mesures.")
            print(URL, "| Actualisation AWS au plus une fois par minute. Ctrl+C pour fermer.", flush=True)
            webbrowser.open_new_tab(URL)
            serveur.serve_forever()


if __name__ == "__main__":
    try:
        lancer()
    except KeyboardInterrupt:
        print("Dashboard arrêté.")
    except Probleme as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, ImportError, KeyError, TypeError):
        sys.exit("Vérifie la configuration JSON et la présence des dossiers pc et cloud/public du projet Visuel.")
