
let waitingChart;
let decisionChart;
let comparisonChart;

async function chargerDashboard() {
    try {
        const response = await fetch("/api/mesures?limite=100");

        if (!response.ok) {
            throw new Error(`Erreur mesures : HTTP ${response.status}`);
        }

        const result = await response.json();
        const mesures = result.mesures || [];

        document.getElementById("total").textContent = result.total;
        document.getElementById("connection").textContent = "Cloud connecté";

        if (mesures.length > 0) {
            document.getElementById("lastMeasure").textContent =
                new Date(mesures[0].recu_le).toLocaleString("fr-FR");
        }

        const comparables = mesures.filter(
            m => m.decision_edge && m.decision_cloud
        );

        const identiques = comparables.filter(
            m => m.decision_edge === m.decision_cloud
        ).length;

        const taux = comparables.length
            ? (identiques / comparables.length * 100)
            : 0;

        document.getElementById("agreement").textContent =
            comparables.length ? taux.toFixed(1) + "%" : "--";

        document.getElementById("accuracy").textContent =
            `Concordance Edge / Cloud : ${identiques} / ${comparables.length} (${taux.toFixed(1)}%)`;

        afficherHistorique(mesures);
        afficherGraphiques(mesures);

    } catch (error) {
        document.getElementById("connection").textContent = "Cloud indisponible";
        console.error("Erreur Dashboard :", error);
    }
}

function afficherHistorique(mesures) {
    const tbody = document.getElementById("historyBody");
    tbody.innerHTML = "";

    mesures.forEach(m => {
        const d = m.donnees;
        const w = d.waiting_times_s || {};

        const tr = document.createElement("tr");

        const values = [
            m.id,
            new Date(m.recu_le).toLocaleString("fr-FR"),
            m.decision_edge || "--",
            m.decision_cloud || "--",
            w.N ?? "--",
            w.S ?? "--",
            w.E ?? "--",
            w.O ?? "--"
        ];

        values.forEach(value => {
            const td = document.createElement("td");
            td.textContent = value;
            tr.appendChild(td);
        });

        tbody.appendChild(tr);
    });
}

function afficherGraphiques(mesures) {
    const ordre = [...mesures].reverse();
    const labels = ordre.map(m => "#" + m.id);

    const voies = ["N", "S", "E", "O"];

    const attente = voies.map(v =>
        ordre.map(m => m.donnees.waiting_times_s?.[v] ?? 0)
    );

    if (waitingChart) waitingChart.destroy();

    waitingChart = new Chart(document.getElementById("waitingChart"), {
        type: "line",
        data: {
            labels,
            datasets: voies.map((v, i) => ({
                label: "Voie " + v,
                data: attente[i],
                tension: 0.3
            }))
        },
        options: { responsive: true }
    });

    const ns = ordre.filter(m => m.decision_cloud === "NS").length;
    const eo = ordre.filter(m => m.decision_cloud === "EO").length;

    if (decisionChart) decisionChart.destroy();

    decisionChart = new Chart(document.getElementById("decisionChart"), {
        type: "doughnut",
        data: {
            labels: ["NS", "EO"],
            datasets: [{ data: [ns, eo] }]
        }
    });

    if (comparisonChart) comparisonChart.destroy();

    comparisonChart = new Chart(document.getElementById("comparisonChart"), {
        type: "bar",
        data: {
            labels,
            datasets: [
                {
                    label: "Décision Edge (1 = EO)",
                    data: ordre.map(m =>
                        m.decision_edge === "EO" ? 1 :
                        m.decision_edge === "NS" ? 0 : null
                    )
                },
                {
                    label: "Décision Cloud (1 = EO)",
                    data: ordre.map(m =>
                        m.decision_cloud === "EO" ? 1 :
                        m.decision_cloud === "NS" ? 0 : null
                    )
                }
            ]
        },
        options: {
            scales: {
                y: {
                    min: 0,
                    max: 1,
                    ticks: {
                        callback: value => value === 1 ? "EO" : "NS"
                    }
                }
            }
        }
    });
}

async function chargerModele() {
    try {
        const response = await fetch("/api/modele/latest");

        if (!response.ok) {
            throw new Error(`Modèle indisponible : HTTP ${response.status}`);
        }

        const modele = await response.json();

        document.getElementById("version").textContent = modele.version;
        document.getElementById("modelVersion").textContent = modele.version;
        document.getElementById("modelFile").textContent = modele.fichier;

        document.getElementById("modelSize").textContent =
            (modele.taille_octets / 1024).toFixed(2) + " KB";

        document.getElementById("modelHash").textContent = modele.sha256;

    } catch (error) {
        document.getElementById("version").textContent = "Indisponible";
        console.error("Erreur modèle :", error);
    }
}

async function chargerAlertes() {
    try {
        const res = await fetch("/api/alertes?limite=50");

        if (!res.ok) {
            throw new Error(`Erreur alertes : HTTP ${res.status}`);
        }

        const data = await res.json();
        const alertes = data.alertes || [];

        document.getElementById("total-alertes").textContent = data.total;

        const tbody = document.getElementById("table-alertes");
        tbody.innerHTML = "";

        if (!alertes.length) {
            tbody.innerHTML =
                '<tr><td colspan="4">Aucune alerte</td></tr>';
            return;
        }

        alertes.forEach(a => {
            const tr = document.createElement("tr");

            const values = [
                new Date(a.heure).toLocaleString("fr-FR"),
                a.origine,
                a.type,
                a.description
            ];

            values.forEach(value => {
                const td = document.createElement("td");
                td.textContent = value;
                tr.appendChild(td);
            });

            tbody.appendChild(tr);
        });

    } catch (error) {
        console.error("Erreur alertes :", error);
    }
}

chargerDashboard();
chargerModele();
chargerAlertes();

setInterval(chargerDashboard, 5000);
setInterval(chargerModele, 30000);
setInterval(chargerAlertes, 5000);


chargerDashboard();
chargerModele();

setInterval(chargerDashboard, 5000);
setInterval(chargerModele, 30000);
