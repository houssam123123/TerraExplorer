# TerraExplorer

**Rover à détection ultrasonique avec passerelle Bluetooth–MQTT et journalisation cloud**<br>
Projet académique • ENSA de Tanger • Génie des systèmes réseaux

Le pilote dirige le rover depuis son PC. À chaque arrêt, un capteur à ultrasons balaie onze directions. Le PC dessine les obstacles, enregistre les mesures et peut transmettre une sélection d’événements à AWS. Le tableau CloudWatch permet de consulter une mission depuis un navigateur, même après l’arrêt du PC.

<p align="center">
<img src="docs/images/front.jpg" width="30%" alt="Rover vu de face et capteur à ultrasons">
<img src="docs/images/side.jpg" width="36%" alt="Profil du châssis et motorisation">
<img src="docs/images/top.jpg" width="28%" alt="Vue de dessus du câblage">
</p>

Les photos montrent le prototype. Les captures AWS proviennent de la démonstration du **29 décembre 2026**. Les captures locales de pilotage et de relecture utilisent la simulation.

## TerraExplorer dans AWS

À **10 h 02 min 18 s UTC**, le rover a enregistré **21,5 °C**, **46 %** d’humidité et un obstacle à **10,3 cm**. Le tableau CloudWatch indique sa source en haut à droite. La fonction Lambda a lu 50 événements dans `TerraExplorerEvents` à 10 h 02 min 34 s UTC.

![Console AWS CloudWatch avec les mesures du rover et une carte des échos](docs/images/aws/cloudwatch-mesures.png)

Les vues de la console ont été recadrées pour protéger les identifiants et les chemins privés. Les deux tableaux intitulés « Vérification par API AWS » présentent les résultats de requêtes en lecture seule. Les captures décrivent la démonstration à la date indiquée.

### 1. AWS IoT Core reçoit les messages

La règle **TerraExplorerIngest** est active. Elle écoute le sujet MQTT `terraexplorer/rover-01/events`.

![Console AWS IoT Core, règle active et sujet MQTT](docs/images/aws/iot-regle.png)

Le filtre SQL retient les événements de `rover-01` dont le champ `event.simulated` vaut `false`. L’action **DynamoDBv2** transmet les champs du message à la table.

![Filtre SQL et action DynamoDBv2 dans la console IoT Core](docs/images/aws/iot-sql.png)

La cible de cette action est **TerraExplorerEvents**. Le rôle IAM reste masqué.

![Détail de la destination de la règle IoT Core](docs/images/aws/iot-destination.png)

### 2. DynamoDB conserve les événements

La table utilise `robot_id` comme clé de partition et `event_id` comme clé de tri. La console indique qu’elle est active.

![Console DynamoDB, état de la table et schéma des clés](docs/images/aws/dynamodb-table.png)

La vue des éléments a renvoyé **50 événements** sur cette page. Les lignes visibles contiennent le nom du rover, les alertes et le contenu de l’événement. Le champ `connected` décrit l’état Bluetooth signalé par le PC. La colonne des identifiants est masquée.

![Résultats dans DynamoDB avec plusieurs événements de rover-01](docs/images/aws/dynamodb-evenements.png)

### 3. Vérifier que les événements sont lus

Dans AWS CloudShell, [TerraCloud.py](TerraCloud.py) a interrogé la table à une minute d’intervalle. Les trois lectures successives ont trouvé **2, puis 4, puis 5 balayages** parmi les 50 événements les plus récents. Les heures et les mesures changent entre les lectures. CloudShell sert ici à vérifier la réception. Le tableau de bord est hébergé dans CloudWatch.

![Trois lectures successives de DynamoDB dans AWS CloudShell](docs/images/aws/cloudshell-lectures.png)

Pour retrouver la mesure du tableau CloudWatch, une seconde vérification a interrogé directement DynamoDB avec `Query` sur la partition `rover-01`. Voici trois événements consécutifs de cette période, du plus récent au plus ancien.

![Trois résultats de Query, dont deux balayages et un événement de statut](docs/images/aws/api-releves.png)

À **10 h 02 min 18 s UTC**, le capteur a mesuré 25,6 cm à 75°, 28,2 cm à 90° et 10,3 cm à 105°. Le minimum des trois valeurs explique les **10,3 cm** affichés dans CloudWatch. La température et l’humidité concordent également. Un événement `status` enregistre l’état de la liaison sans ajouter de mesure.

### 4. CloudFormation déploie le tableau CloudWatch

La console de création de pile montre le fichier [TerraExplorer-CloudWatch.yaml](cloud/TerraExplorer-CloudWatch.yaml) utilisé pour le déploiement.

![Chargement du modèle YAML dans la console CloudFormation](docs/images/aws/cloudformation-yaml.png)

Les quatre ressources de la pile **TerraExplorerCloud** ont atteint l’état `CREATE_COMPLETE`. La vérification a aussi comparé la cible du widget CloudWatch à la [fonction Lambda](cloud/lambda/index.py) déployée. Elles correspondent. La table DynamoDB et la règle IoT existent séparément de cette pile.

![États renvoyés par CloudFormation et vérification de la fonction Lambda appelée par CloudWatch](docs/images/aws/api-pile.png)

À **09 h 58 min 42 s UTC**, le PC signalait encore une déconnexion Bluetooth. CloudWatch avait déjà lu 50 événements, mais la session affichée ne contenait aucun balayage. Les tirets indiquent des mesures absentes. Après reconnexion, les valeurs sont apparues dans la capture en tête de page.

![Capture CloudWatch avant la reprise des balayages](docs/images/aws/cloudwatch-attente.png)

## Essai en deux minutes

Avec Python 3.10 ou plus récent, lancer depuis la racine du projet la démonstration du tableau de bord. Elle fonctionne sans matériel, sans compte AWS et sans installation de bibliothèque supplémentaire.

```sh
python pc/dashboard.py --source demo
```

Ouvrir [le tableau local](http://127.0.0.1:8765/) dans un navigateur, choisir une session et cliquer sur **Lire**. La démonstration inclut des mesures absentes pour illustrer les interruptions. Utiliser Ctrl+C dans le terminal pour quitter.

Pour essayer le pilotage dans une fenêtre Tkinter, ouvrir un second terminal.

```sh
python LancerTerraExplorer.py --simulate --sim-dht
```

Maintenir **W, A, S, D** ou une flèche pour rouler. Relâcher pour s’arrêter. **Espace** ou **Échap** force l’arrêt. **Y** actionne le klaxon. Les mesures simulées restent séparées des mesures du robot. Pour revoir cette simulation, arrêter le serveur de démonstration, puis exécuter `python pc/dashboard.py --source local --simulation-db`.

## Pilotage et détection

<p align="center">
<img src="docs/images/pilotage.png" width="49%" alt="Carte 2D et commandes du simulateur">
<img src="docs/images/radar.png" width="49%" alt="Échos du radar local">
</p>

La carte cumule les échos autour des positions estimées. Le radar montre le dernier balayage dans le repère du rover. La distance frontale est le minimum des échos valides à 75°, 90° et 105°. Une case vide indique une mesure indisponible. La position est estimée à partir des commandes moteur et du temps écoulé. Elle peut dériver avec le sol, la batterie ou le patinage.

**Le pilote reste responsable de l’arrêt.** L’alerte d’obstacle ne freine pas le rover. Le balayage s’interrompt pendant les déplacements. Attendre deux balayages à l’arrêt, soit environ 5 à 7 secondes, pour confirmer les échos.

## Matériel et câblage

| Module | Broches Arduino Uno avec Sensor Shield |
|---|---|
| L298N, entrées IN1 à IN4 | D2, D4, D7, D8 |
| L298N, ENA et ENB | D5 et D6 en PWM, cavaliers d’activation à retirer si installés |
| HC-05, Bluetooth série | D0 RX et D1 TX, 9 600 bauds |
| HC-SR04, ultrasons | ECHO sur A0, TRIG sur A1 |
| Servomoteur SG90 | Signal sur A2 |
| DHT11 facultatif | Signal sur D3 |
| Buzzer | D11 |

1. Couper les alimentations et vérifier la tension de chaque module, l’adaptation des niveaux logiques, la masse commune et la capacité de l’alimentation sous charge. Garder les moteurs hors du circuit 5 V USB. Ne pas relier entre elles deux sorties régulées.
2. Débrancher le HC-05 de D0/D1 pour le téléversement. Dans Arduino IDE, choisir **Uno**, le port USB et la bibliothèque **Servo**. Ouvrir [le sketch](firmware/TerraExplorerV2/TerraExplorerV2.ino).
3. Pour le DHT11, vérifier D3, ajouter **DHT sensor library by Adafruit** et **Adafruit Unified Sensor**, puis passer `ENABLE_DHT11` à `1`. Sa valeur initiale est `0`.
4. Téléverser le programme, couper l’alimentation, reconnecter le HC-05 puis appairer le PC. Faire les premiers tests roues surélevées. Vérifier le sens des moteurs, le centre du servo et l’arrêt à la perte de liaison. Le délai de surveillance du firmware est de 750 ms.

## Utiliser le rover

Créer un environnement Python isolé et installer les dépendances. Exemple sous PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m serial.tools.list_ports -v
Copy-Item config.example.json config.json -NoClobber
```

Renseigner le port Bluetooth **sortant** dans `config.json`. COM5 est un exemple. Fermer le moniteur série et toute autre application qui utilise ce port. Démarrer le pilote puis, dans un autre terminal, le tableau de bord.

```powershell
python LancerTerraExplorer.py --config config.json
```

```powershell
python pc/dashboard.py --source local --config config.json
```

Le premier programme communique avec le robot. Le second lit la base SQLite du PC sur [127.0.0.1:8765](http://127.0.0.1:8765/). Les cartes et la chronologie permettent de comparer les échantillons de deux sessions. La fenêtre de relecture reste stable pendant la consultation. Cliquer sur **Actualiser la relecture** pour reprendre les derniers événements disponibles.

![Relecture locale avec données fictives](docs/images/supervision.png)

[Voir la comparaison de deux missions simulées](docs/images/sessions.png)

## Du rover au cloud

| Étape | Rôle |
|---|---|
| Arduino et HC-05 | Mesurer de 15° à 165° par pas de 15° et transmettre les trames au PC. |
| Passerelle Python | Valider les trames, enregistrer les événements dans SQLite et préparer les envois MQTT. |
| AWS IoT Core | Accepter les publications authentifiées par certificat et confier les événements à une règle. |
| DynamoDB | Conserver les événements par rover et par identifiant chronologique. |
| Lambda et CloudWatch | Lire les données et afficher les distances, les alertes et l’historique dans un tableau privé. |

Le tableau CloudWatch reste accessible indépendamment de CloudShell. Les commandes moteur restent sur le PC. Pour examiner toutes les fonctions du widget hors ligne, consulter le [rendu de démonstration avec des données fictives](docs/images/cloudwatch.png).

**AWS et le courtier MQTT local sont désactivés par défaut.** La simulation ne transmet rien à AWS. Consulter le [guide cloud](cloud/README.md) pour les paramètres IoT, les permissions, le [modèle CloudFormation](cloud/TerraExplorer-CloudWatch.yaml) et le [code Lambda](cloud/lambda/index.py). L’utilisation de services AWS peut entraîner des frais.

## Tests hors ligne

Depuis la racine, sous PowerShell, avec Python, Node.js et un compilateur g++ disponible pour les tests du firmware.

```powershell
$env:PYTHONPATH = "pc"
python -m unittest discover -s tests -p "test_*.py"
node --test tests/test_session_model.cjs tests/test_visual_dom.cjs
python tests/run_firmware_mock.py
python LancerTerraExplorer.py --simulate --headless --sim-dht --seconds 5
```

Sous Linux ou macOS, utiliser `export PYTHONPATH=pc` pour la première ligne. Les tests couvrent le protocole, la file d’envoi, le tableau web et le rendu Lambda. Le firmware est testé sur ordinateur avec des composants simulés. Valider séparément la compilation pour la carte et les essais physiques.

## Confidentialité

Conserver les clés, certificats, configurations actives, bases SQLite et exports hors du dépôt. Vérifier les fichiers suivis par Git avant chaque publication, y compris les images. Les exemples emploient des identifiants génériques.
