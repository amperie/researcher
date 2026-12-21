"""An independent worker that only needs the standard library."""
import json
import math
import random
import sys


def evaluate(state, config):
    rng = random.Random(config["seed"])
    def sample():
        x = rng.uniform(-1, 1)
        return x, 2*x + 1 + rng.gauss(0, .15)
    train = [sample() for _ in range(80)]
    test = [sample() for _ in range(120)]
    avg = sum(y for _,y in train)/len(train)
    center = sum(x for x,_ in train)/len(train)
    slope = sum((x-center)*(y-avg) for x,y in train)/sum((x-center)**2 for x,_ in train)
    rows = [{"x": x, "expected": y, "constant": avg, "linear": avg+slope*(x-center)} for x,y in test]
    def score(key):
        errors = [row[key]-row["expected"] for row in rows]
        if state["metric"] == "MAE":
            return sum(map(abs,errors))/len(rows)
        return math.sqrt(sum(e**2 for e in errors)/len(rows))
    scores = {k: round(score(k),5) for k in ("constant","linear")}
    return {"scores": state.get("scores", [])+[scores],
            "_view": {"title": "Independent trial "+str(config["seed"]),
                      "metrics": scores, "presentation": {"title":state["metric"],"guide":"Lower error is better."},
                      "files":[{"name":key,"value":rows} for key in scores]}}


def report(state, config):
    wins = sum(s["linear"] < s["constant"] for s in state["scores"])
    return {"wins":wins, "next": "Evaluate robustness to outliers" if wins else "Recheck fit",
            "_view":{"title":"Review", "summary":f"Linear model won {wins} held-out trials."}}


if __name__ == "__main__":
    request = json.load(sys.stdin)
    if request["api"] != "researcher/1":
        raise ValueError("Unsupported protocol")
    params = request["params"]
    result = {"evaluate":evaluate,"report":report}[request["method"]](params["state"], params["config"])
    print(json.dumps(dict(api="researcher/1",result=result)))
