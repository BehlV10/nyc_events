import json, hashlib, sys, datetime as d
data = json.load(open('/tmp/full.json')); today = d.date.today(); near = str(today + d.timedelta(days=2))
for v in data["venues"]:
    v["events"] = [e for e in v.get("events") or [] if str(e.get("date"))[:10] <= near or int(hashlib.sha1((str(e.get("name"))).encode()).hexdigest(), 16) % 100 < 12]
json.dump(data, open('/tmp/events.json', 'w')); print("Z OUT sample", sum(len(v["events"]) for v in data["venues"]), data["generated_at"])
