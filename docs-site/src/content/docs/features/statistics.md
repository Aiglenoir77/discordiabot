---
title: "Statistiques du serveur"
---

<figure class="dx-window">
  <a href="../assets/screens/stats.webp"><img src="../assets/screens/stats.webp" alt="Membres, messages, vocal et membres actifs sur la période choisie." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Membres, messages, vocal et membres actifs sur la période choisie.</figcaption>
</figure>

Le tableau de bord affiche l'activité sur 7 jours, 30 jours, 90 jours ou un an :

- évolution du nombre de membres, arrivées et départs ;
- messages et minutes de vocal par jour ;
- carte de chaleur par jour et par heure, pour choisir le bon moment d'une annonce ;
- classements des salons et des membres.

<figure class="dx-window">
  <a href="../assets/screens/stats-rankings.webp"><img src="../assets/screens/stats-rankings.webp" alt="Les salons et les membres les plus actifs." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Les salons et les membres les plus actifs.</figcaption>
</figure>

Toutes les données de la période s'exportent en CSV. Dans Discord, `/stats` résume les 7 derniers jours.

## Salons compteurs

Un salon vocal peut afficher une valeur du serveur dans son nom, par exemple « Membres : 248 ». Variables : `{members}`, `{humans}`, `{bots}`, `{online}`, `{boosts}` et `{voice}`. La mise à jour a lieu au plus toutes les 10 minutes, car Discord limite les renommages.

### Créer un compteur

1. Donnez au bot **Gérer les salons**.
2. Dans **Salons compteurs**, choisissez une catégorie et un modèle, par exemple `👥 Membres : {members}`, ou prenez un salon vocal existant.
3. Le nom change au prochain passage.

| Variable | Valeur |
|---|---|
| `{members}`, `{humans}`, `{bots}` | Tous les membres, sans les bots, bots seuls |
| `{online}` | Membres en ligne |
| `{boosts}` | Boosts du serveur |
| `{voice}` | Personnes en vocal |

Pour éviter que des membres y entrent, retirez la permission **Se connecter** à @everyone dans ce salon.

## Ce qui est enregistré

Uniquement des compteurs : un jour, un salon, un membre, un nombre. Le contenu des messages n'est jamais lu par ce module. Les bots et le salon AFK sont exclus. Vous choisissez la durée de conservation, de 7 jours à 10 ans.

La durée de conservation est de 365 jours au départ. Les chiffres commencent à l'activation du module : Discord ne fournit pas l'activité passée.
