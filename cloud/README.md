# Configurer la journalisation et le tableau AWS

Cette partie est facultative. Les fichiers fournis ne lancent aucun déploiement au téléchargement ni au démarrage de la démo. La création de ressources, le stockage, les publications et les consultations peuvent être facturés. Prévoir un budget et limiter la durée des essais.

## 1. Préparer les paramètres

Les exemples utilisent `eu-north-1`, le rover `rover-01` et la table `TerraExplorerEvents`. Choisir une seule région pour le projet. Les utilitaires autonomes visent Stockholm. Pour changer de région ou d’identifiant, harmoniser la configuration PC, les politiques, la règle, le modèle et les utilitaires.

Dans des copies privées des modèles JSON, remplacer `ACCOUNT_ID` et `REGION` par les valeurs du compte de destination. Garder les substitutions CloudFormation telles quelles dans le YAML. Ne jamais placer de clé permanente, de certificat ou de secret dans le modèle.

## 2. Relier IoT Core à DynamoDB

1. Créer la table à la demande selon [table.example.json](table.example.json). La clé de partition `robot_id` et la clé de tri `event_id` sont de type chaîne. Chaque enregistrement contient un objet `event` et un dictionnaire `alerts`. Le préfixe temporel de la clé de tri permet de lire les événements récents en premier.
2. Dans IAM, créer le rôle de service `TerraExplorerIngestRole` avec la [relation de confiance](policies/rule-role-trust.json) restreinte à la règle `TerraExplorerIngest`. Lui associer la [permission d’écriture](policies/rule-role-write.json) limitée à `PutItem` pour ce rover.
3. Dans IoT Core, créer la règle `TerraExplorerIngest` selon [rule.example.json](rule.example.json). Choisir SQL 2016-03-23, l’action DynamoDBv2 et le rôle précédent. Utiliser l’ARN exact du rôle créé, y compris le chemin `service-role/` s’il existe. L’exemple laisse la règle désactivée. Vérifier les paramètres puis l’activer uniquement pour les essais souhaités.
4. Créer un certificat client X.509 dédié et lui attacher la [politique de publication](policies/iot-publish-only.json). Elle autorise le client `terra-rover-01` à se connecter et publier sur `terraexplorer/rover-01/events`. Activer le certificat pour les essais. Protéger sa clé privée sur le PC.

Le PC publie en MQTT avec TLS mutuel sur le port 8883. Il n’écoute aucune commande venant du cloud. Un accusé MQTT confirme la réception par le courtier. Vérifier l’écriture séparément dans DynamoDB avec la partition `rover-01`.

## 3. Activer la passerelle sur le PC

Depuis la racine, créer une configuration privée sans écraser les réglages existants.

```powershell
Copy-Item config.example.json config.aws.active.json -NoClobber
```

Dans cette copie, définir le port Bluetooth et choisir un nouveau `data_dir`, par exemple `data-aws`, si la base existante utilise une autre destination. Configurer la section `aws` comme suit.

| Champ | Valeur à renseigner |
|---|---|
| `region` et `endpoint` | Région et nom d’hôte du point de terminaison de données IoT ATS, sans protocole ni port |
| `ca_file` | Chemin privé vers l’autorité racine Amazon utilisée par le point de terminaison |
| `cert_file` et `key_file` | Chemins vers le certificat du client et sa clé privée, hors du dépôt |
| `enabled` | `true` une fois les paramètres vérifiés |
| `profile` | Laisser vide pour la publication par certificat et pour le tableau CloudWatch |

Les chemins relatifs sont résolus à partir du dossier de configuration. Vérifier la liaison Bluetooth puis démarrer le pilote.

```powershell
python LancerTerraExplorer.py --config config.aws.active.json --new-only
```

L’option `--new-only` conserve les envois antérieurs en attente et les ignore pour cette exécution. Une relance sans cette option pourra les reprendre. Le réglage initial limite les tentatives à 300 par jour UTC et par base SQLite. Cette limite locale ne plafonne pas les frais du compte. Les intervalles de balayage et de signal de présence sont réglés à 60 secondes pour AWS. Les transitions d’alerte et de connexion peuvent partir plus tôt.

Pour un courtier Mosquitto local, activer séparément `mqtt_local.enabled` et vérifier que le courtier écoute sur la boucle locale au port 1883. Ce courtier reste facultatif pour AWS.

## 4. Consulter le tableau hébergé

Dans CloudFormation, examiner [TerraExplorer-CloudWatch.yaml](TerraExplorer-CloudWatch.yaml) avant toute création de pile. Le modèle suppose la table existante. Il définit quatre ressources.

| Ressource | Fonction |
|---|---|
| Tableau CloudWatch | Affiche le widget privé dans la console. |
| Fonction Lambda | Exécute `index.handler` sous Python 3.13 pour générer le HTML. |
| Rôle IAM | Autorise la requête DynamoDB pour la seule partition du rover et l’écriture des journaux de cette fonction. |
| Groupe de journaux | Conserve les journaux de la fonction pendant sept jours. |

La [source Python de la fonction](lambda/index.py) est identique au bloc `Code.ZipFile` du YAML. Une seule fonction est nécessaire. En cas de modification, synchroniser les deux fichiers et relancer les tests.

Après un déploiement volontaire, ouvrir la sortie `DashboardURL` de la pile avec une identité autorisée à consulter le tableau et à invoquer cette fonction. Examiner puis autoriser le widget personnalisé. Choisir une actualisation d’une minute pendant les essais. Chaque actualisation interroge DynamoDB. Le tableau présente jusqu’à 50 événements par page et permet une relecture manuelle avec **Revoir**.

## 5. Distinguer les autres interfaces

| Fichier | Usage |
|---|---|
| `pc/dashboard.py --source local` | Serveur de consultation sur le PC, alimenté par SQLite. Les fichiers de [public](public/index.html) constituent son interface. |
| `pc/dashboard.py --source aws --config config.aws.active.json` | Même serveur local, avec une lecture DynamoDB par un profil existant. Installer `requirements-dashboard.txt` et renseigner `aws.profile`. |
| `DashboardAWS.py` | Variante locale utilisant AWS CLI et un profil de lecture déjà connecté. |
| `TerraCloud.py` | Export HTML autonome depuis CloudShell. Le fichier téléchargé reste figé. Garder ce rapport privé. |

Pour un accès direct à DynamoDB, utiliser un profil dédié avec la [politique de lecture](policies/viewer-read-only.json). Le widget CloudWatch utilise son propre rôle. Aucune installation d’AWS CLI sur le PC n’est nécessaire pour le widget.

## Contrôles en fin de séance

Fermer le pilote et interrompre les lectures périodiques. Vérifier les ressources actives et la facturation dans le compte utilisé. La table et la règle IoT ont un cycle de vie distinct de celui de la pile du tableau de bord. Décider de la conservation des données avant toute opération irréversible.
