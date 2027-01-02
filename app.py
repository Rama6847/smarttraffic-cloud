"""API Cloud : modele MLP de reference."""
import hashlib
import json
import os
import sqlite3
import time
import secrets
from datetime import datetime, timezone
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi import Request

import numpy as np
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import Optional

# StandardScaler de l'entrainement (memes valeurs que dans l'ESP32)
MOYENNE = np.array([296.7373665, 302.7363300, 286.3049152, 302.0772489,
                    1.24085714, 0.94457143, 0.96628571, 0.92857143])
ECHELLE = np.array([133.9398335, 132.4799853, 141.4091752, 129.9317716,
                    3.25821851, 2.67599097, 2.64391602, 2.59802908])
DOSSIER = os.path.dirname(os.path.abspath(__file__))
FICHIER = os.path.join(DOSSIER, "mlp_poids.npz")
BASE = os.path.join(DOSSIER, "cloud.db")   # effacee au redemarrage sur Render
VERSION_MODELE = "1.0"
CLE_API = os.environ.get("CLE_API")        # definie dans Render


def charger(chemin):
    data = np.load(chemin, allow_pickle=False)
    couches = json.loads(str(data["couches"]))
    return couches, data


def inferer(x, couches, poids):
    for i, couche in enumerate(couches):
        x = x @ poids[f"w{i}"] + poids[f"b{i}"]
        if couche["activation"] == "relu":
            x = np.maximum(x, 0)
        elif couche["activation"] == "sigmoid":
            x = 1 / (1 + np.exp(-x))
    return x


class Voies(BaseModel):
    N: float = Field(ge=0)
    S: float = Field(ge=0)
    E: float = Field(ge=0)
    O: float = Field(ge=0)


class Demande(BaseModel):
    distances_cm: Voies
    waiting_times_s: Voies


app = FastAPI(title="SmartTraffic Cloud")
from fastapi.responses import JSONResponse

@app.middleware("http")
async def verifier_cle_api(request: Request, call_next):

    # Routes nécessitant une authentification
    path = request.url.path

    routes_protegees = (
        path == "/predict"
        or path.startswith("/api/")
    )

    if routes_protegees:

        # Refuser les requêtes si la clé n'est pas configurée
        if not CLE_API:
            return JSONResponse(
                status_code=503,
                content={"detail": "Authentification non configuree"}
            )

        # Récupérer la clé envoyée dans l'en-tête HTTP
        cle_recue = request.headers.get("X-API-Key")

        # Vérifier la clé API
        if not cle_recue or not secrets.compare_digest(
            cle_recue, CLE_API
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Cle API invalide ou absente"}
            )

    return await call_next(request)
  
DOSSIER = os.path.dirname(os.path.abspath(__file__))

app.mount(
    "/static",
    StaticFiles(directory=os.path.join(DOSSIER, "static")),
    name="static"
)

templates = Jinja2Templates(
    directory=os.path.join(DOSSIER, "templates")
)
modele = charger(FICHIER) if os.path.exists(FICHIER) else None

@app.get("/dashboard")
def dashboard(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={}
    )

@app.get("/")
def etat():
    return {"service": "SmartTraffic Cloud", "modele_charge": modele is not None}


@app.post("/predict")
def predict(demande: Demande):
    if modele is None:
        raise HTTPException(503, "mlp_poids.npz absent")
    d, w = demande.distances_cm, demande.waiting_times_s
    brut = np.array([d.N, d.S, d.E, d.O, w.N, w.S, w.E, w.O])
    debut = time.perf_counter()
    x = ((brut - MOYENNE) / ECHELLE).astype(np.float32)
    p = float(inferer(x[None, :], *modele)[0, 0])
    latence = (time.perf_counter() - debut) * 1000
    return {"probabilite_eo": round(p, 6),
            "decision": "EO" if p >= 0.5 else "NS",
            "latence_inference_ms": round(latence, 4)}


# ---------------------------------------------------------
# Mesures envoyees par le Fog
# ---------------------------------------------------------

def base():
    db = sqlite3.connect(BASE)
    db.execute("CREATE TABLE IF NOT EXISTS mesures ("
               "id INTEGER PRIMARY KEY, recu_le TEXT, donnees TEXT, "
               "decision_edge TEXT, decision_cloud TEXT)")
    return db


@app.post("/api/mesures", status_code=201)
def ajouter_mesure(mesure: dict):
    if "distances_cm" not in mesure or "waiting_times_s" not in mesure:
        raise HTTPException(422, "distances_cm et waiting_times_s requis")

    mlp = mesure.get("mlp")
    edge = mlp.get("axe_prioritaire") if isinstance(mlp, dict) else None

    # Pas de prediction si une valeur manque (capteur en panne)
    try:
        demande = Demande(distances_cm=mesure["distances_cm"],
                          waiting_times_s=mesure["waiting_times_s"])
        cloud = predict(demande)["decision"]
    except (ValueError, HTTPException):
        cloud = None

    db = base()
    with db:
        numero = db.execute(
            "INSERT INTO mesures (recu_le, donnees, decision_edge, "
            "decision_cloud) VALUES (?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"),
             json.dumps(mesure), edge, cloud)).lastrowid
    db.close()
    return {"id": numero, "decision_edge": edge, "decision_cloud": cloud}


@app.get("/api/mesures")
def lire_mesures(limite: int = 20):
    db = base()
    total = db.execute("SELECT COUNT(*) FROM mesures").fetchone()[0]
    lignes = db.execute(
        "SELECT id, recu_le, donnees, decision_edge, decision_cloud "
        "FROM mesures ORDER BY id DESC LIMIT ?",
        (max(1, min(limite, 200)),)).fetchall()
    db.close()
    return {"total": total, "mesures": [
        {"id": i, "recu_le": t, "donnees": json.loads(d),
         "decision_edge": e, "decision_cloud": c}
        for i, t, d, e, c in lignes]}


# ---------------------------------------------------------
# Modele servi par le Cloud
# ---------------------------------------------------------

@app.get("/api/modele/latest")
def modele_latest():
    if not os.path.exists(FICHIER):
        raise HTTPException(404, "aucun modele")
    with open(FICHIER, "rb") as f:
        contenu = f.read()
    return {"version": VERSION_MODELE,
            "fichier": "mlp_poids.npz",
            "taille_octets": len(contenu),
            "sha256": hashlib.sha256(contenu).hexdigest(),
            "url": "/api/modele/fichier"}


@app.get("/api/modele/fichier")
def modele_fichier():
    if not os.path.exists(FICHIER):
        raise HTTPException(404, "aucun modele")
    return FileResponse(FICHIER, filename="mlp_poids.npz")

# ---------------------------------------------------------
# Alertes envoyees par le Fog
# ---------------------------------------------------------

def base_alertes():
    db = sqlite3.connect(BASE)
    db.execute(
        "CREATE TABLE IF NOT EXISTS alertes ("
        "id INTEGER PRIMARY KEY, "
        "recu_le TEXT, "
        "origine TEXT, "
        "type TEXT, "
        "description TEXT)"
    )
    return db


@app.post("/api/alertes", status_code=201)
def ajouter_alerte(alerte: dict):
    origine = alerte.get("source") or alerte.get("origine") or "FOG"
    type_alerte = alerte.get("type")
    description = alerte.get("description")

    if not type_alerte or not description:
        raise HTTPException(422, "type et description requis")

    # Optionnel : ajouter la direction si presente
    direction = alerte.get("direction")
    if direction and f"({direction})" not in description:
        description = f"[{direction}] {description}"

    db = base_alertes()
    with db:
        numero = db.execute(
            "INSERT INTO alertes (recu_le, origine, type, description) "
            "VALUES (?, ?, ?, ?)",
            (
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                str(origine),
                str(type_alerte),
                str(description),
            ),
        ).lastrowid
    db.close()
    return {"id": numero}


@app.get("/api/alertes")
def lire_alertes(limite: int = 50):
    db = base_alertes()
    total = db.execute("SELECT COUNT(*) FROM alertes").fetchone()[0]
    lignes = db.execute(
        "SELECT id, recu_le, origine, type, description "
        "FROM alertes ORDER BY id DESC LIMIT ?",
        (max(1, min(limite, 200)),),
    ).fetchall()
    db.close()
    return {
        "total": total,
        "alertes": [
            {
                "id": i,
                "heure": t,
                "origine": o,
                "type": ty,
                "description": desc,
            }
            for i, t, o, ty, desc in lignes
        ],
    }

