"""API Cloud : modele MLP de reference."""
import json
import os
import time

import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# StandardScaler de l'entrainement (memes valeurs que dans l'ESP32)
MOYENNE = np.array([296.7373665, 302.7363300, 286.3049152, 302.0772489,
                    1.24085714, 0.94457143, 0.96628571, 0.92857143])
ECHELLE = np.array([133.9398335, 132.4799853, 141.4091752, 129.9317716,
                    3.25821851, 2.67599097, 2.64391602, 2.59802908])
FICHIER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "mlp_poids.npz")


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
modele = charger(FICHIER) if os.path.exists(FICHIER) else None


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