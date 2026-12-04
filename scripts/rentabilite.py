#!/usr/bin/env python3
"""Rentabilité écologique de GreenSkill : coût de l'analyse (tokens) face au gain du code corrigé.

  E_skill  = tokens_entree × e_in + tokens_cache × e_cache + tokens_sortie × e_out
  gain     = (secondes_CPU_économisées × P_coeur × PUE / 3600) + (Go_économisés × kWh/Go × 1000)   [Wh par exécution]
  N        = E_skill / gain                    → nombre d'exécutions pour rembourser l'analyse
  jours    = N / exécutions_par_jour

Trois scénarios, du plus favorable au plus défavorable au skill :
  optimiste  = tokens peu coûteux + gains valorisés haut
  médian     = valeurs médianes
  pessimiste = tokens coûteux + gains valorisés bas

Exemples :
  python scripts/rentabilite.py --tokens-entree 40000 --tokens-cache 250000 --tokens-sortie 8000 \
         --gain-cpu-s 0.0107 --executions-jour 2000
  python scripts/rentabilite.py --tokens-json tokens.json --bench resultats.json \
         --cas "PY003" --executions-jour 2000
"""
import argparse
import json
import os
import sys

ICI = os.path.dirname(os.path.abspath(__file__))


def charger_hypotheses(chemin):
    with open(chemin, encoding="utf-8") as fh:
        return json.load(fh)


def scenarios(h):
    def p(cle, niveau):
        return h[cle][niveau]
    return {
        "optimiste": dict(e_out=p("wh_par_1k_tokens_sortie", "bas"), e_in=p("wh_par_1k_tokens_entree", "bas"),
                          e_cache=p("wh_par_1k_tokens_cache", "bas"), w=p("puissance_par_coeur_w", "haut"),
                          pue=p("pue", "haut"), kwh_go=p("kwh_par_go_reseau", "haut")),
        "médian": dict(e_out=p("wh_par_1k_tokens_sortie", "median"), e_in=p("wh_par_1k_tokens_entree", "median"),
                       e_cache=p("wh_par_1k_tokens_cache", "median"), w=p("puissance_par_coeur_w", "median"),
                       pue=p("pue", "median"), kwh_go=p("kwh_par_go_reseau", "median")),
        "pessimiste": dict(e_out=p("wh_par_1k_tokens_sortie", "haut"), e_in=p("wh_par_1k_tokens_entree", "haut"),
                           e_cache=p("wh_par_1k_tokens_cache", "haut"), w=p("puissance_par_coeur_w", "bas"),
                           pue=p("pue", "bas"), kwh_go=p("kwh_par_go_reseau", "bas")),
    }


def lire_tokens(chemin):
    """Accepte la sortie JSON de `claude -p --output-format json` (champ usage) ou un résumé maison."""
    with open(chemin, encoding="utf-8") as fh:
        d = json.load(fh)
    if isinstance(d, dict) and "runs" in d:  # format de mesurer_tokens.py : on prend le run « skill »
        d = next((r for r in d["runs"] if r.get("mode") == "skill"), d["runs"][0])
    u = d.get("usage", d)
    return (u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
            u.get("cache_read_input_tokens", 0),
            u.get("output_tokens", 0))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tokens-entree", type=int, default=0, help="tokens d'entrée non cachés (+ création de cache)")
    ap.add_argument("--tokens-cache", type=int, default=0, help="tokens lus depuis le cache")
    ap.add_argument("--tokens-sortie", type=int, default=0)
    ap.add_argument("--tokens-json", help="fichier JSON contenant un champ usage")
    ap.add_argument("--gain-cpu-s", type=float, default=0.0, help="secondes CPU économisées par exécution")
    ap.add_argument("--gain-octets", type=float, default=0.0, help="octets réseau économisés par exécution")
    ap.add_argument("--bench", help="fichier JSON de benchmark ({resultats: [{cas, gain_s}]}) : prend gain_s du cas choisi")
    ap.add_argument("--cas", help="préfixe du cas dans le fichier bench (ex. PY003)")
    ap.add_argument("--executions-jour", type=float, default=1000)
    ap.add_argument("--hypotheses", default=os.path.join(ICI, "hypotheses.json"))
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    t_in, t_cache, t_out = a.tokens_entree, a.tokens_cache, a.tokens_sortie
    if a.tokens_json:
        t_in, t_cache, t_out = lire_tokens(a.tokens_json)
    gain_cpu = a.gain_cpu_s
    if a.bench:
        with open(a.bench, encoding="utf-8") as fh:
            res = json.load(fh)["resultats"]
        choix = [r for r in res if not a.cas or r["cas"].startswith(a.cas)]
        if not choix:
            sys.exit(f"Aucun cas « {a.cas} » dans {a.bench}")
        gain_cpu = choix[0]["gain_s"]
        print(f"Gain mesuré repris du benchmark : {choix[0]['cas']} → {gain_cpu*1000:.2f} ms/exécution")
    if not (t_in or t_cache or t_out):
        sys.exit("Indiquez les tokens consommés (--tokens-* ou --tokens-json).")
    if gain_cpu <= 0 and a.gain_octets <= 0:
        sys.exit("Indiquez un gain par exécution (--gain-cpu-s, --gain-octets ou --bench).")

    h = charger_hypotheses(a.hypotheses)
    co2 = h["gco2_par_kwh"]
    print(f"Tokens : entrée {t_in:,} · cache {t_cache:,} · sortie {t_out:,}".replace(",", " "))
    print(f"Gain par exécution : {gain_cpu*1000:.3f} ms CPU · {a.gain_octets:.0f} octets · "
          f"{a.executions_jour:.0f} exécutions/jour\n")
    print("| Scénario | Coût analyse (Wh) | Gain / exécution (mWh) | Exécutions pour rentabiliser | Délai | Gain net sur 1 an (Wh) | CO₂ net 1 an, mix France / monde (g) |")
    print("|---|---|---|---|---|---|---|")
    for nom, s in scenarios(h).items():
        e_skill = (t_in * s["e_in"] + t_cache * s["e_cache"] + t_out * s["e_out"]) / 1000
        gain_wh = gain_cpu * s["w"] * s["pue"] / 3600 + (a.gain_octets / 1e9) * s["kwh_go"] * 1000
        n = e_skill / gain_wh if gain_wh else float("inf")
        jours = n / a.executions_jour if a.executions_jour else float("inf")
        delai = f"{jours*24:.1f} h" if jours < 1 else f"{jours:.1f} j"
        net_an = gain_wh * a.executions_jour * 365 - e_skill
        print(f"| {nom} | {e_skill:.2f} | {gain_wh*1000:.4f} | {n:,.0f} | {delai} | {net_an:,.1f} | "
              f"{net_an/1000*co2['france']:,.1f} / {net_an/1000*co2['monde']:,.1f} |".replace(",", " "))
    print("\nToutes les conversions énergétiques reposent sur scripts/hypotheses.json (hypothèses à sourcer).")


if __name__ == "__main__":
    main()
