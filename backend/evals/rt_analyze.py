import json, collections
R = json.load(open('/app/.eval_data/sep28k/report/rt_replay.json'))
P = lambda c, k: c[k] >= 2
tot = collections.Counter(); lat = []; e2e = []; states = collections.Counter()
for r in R:
    s1 = [m for m in r['messages'] if m['topic'] == 'system1']
    print(r['episode'], 'agent', r['agent_joined'], 'hops', len(s1), 'labeled clips', len(r['clips']))
    for m in s1:
        b = m['body']; a, z = b['start_sec'], b['end_sec']
        cl = [c for c in r['clips'] if c['t0'] < z and c['t1'] > a]
        inter = sum(P(c, 'Interjection') for c in cl)
        stut = sum(any(P(c, k) for k in ('Prolongation', 'Block', 'SoundRep', 'WordRep')) for c in cl)
        quiet = sum(any(P(c, k) for k in ('NoSpeech', 'NaturalPause', 'Block')) for c in cl)
        lat.append(b.get('latency_ms', 0)); e2e.append(m['t_recv'] - z); states[b['state']] += 1
        tot['win'] += 1
        tot['win_inter'] += inter > 0; tot['ff'] += b['state'] == 'fewer_fillers'
        tot['ff_hit'] += b['state'] == 'fewer_fillers' and inter > 0
        tot['inter_flagged'] += inter > 0 and b['fillers'] > 0
        tot['win_quiet'] += quiet > 0; tot['kt'] += b['state'] == 'keep_talking'
        tot['kt_hit'] += b['state'] == 'keep_talking' and quiet > 0
        tot['win_stut'] += stut > 0; tot['stut_on_track'] += stut > 0 and b['state'] == 'on_track'
        print(f"  {a:5.1f}-{z:5.1f} recv+{m['t_recv']-z:4.1f}s {b['state']:13s} wpm {b['wpm']:3} fill {b['fillers']} | lab: clips {len(cl)} interj {inter} stut {stut} quiet {quiet} | {b.get('nudge','')}")
lat.sort(); e2e.sort()
print(dict(tot)); print(dict(states))
print('coach latency ms median', lat[len(lat)//2], 'max', lat[-1])
print('window-end -> nudge s median', round(e2e[len(e2e)//2], 2), 'max', round(e2e[-1], 2))
