"""Synthetic, offline planner benchmark. Run with python -m scripts.bench_planner."""
import argparse
import hashlib
import json
import statistics
import sys
import time
import tracemalloc
from app.engine import seed, compute_cascade, generate_options


def workload(scale):
    vehicles, bookings, crew = seed()
    def expand(rows, keys):
        return [dict(row, **{key: f"{row[key]}-{i}" for key in keys if row.get(key)})
                for i in range(scale) for row in rows]
    return (expand(vehicles, ['id']),
            expand(bookings, ['id', 'booking_id', 'vehicle_id', 'connecting_vehicle_id']),
            expand(crew, ['vehicle_id']))


def run(scale, repeats, memory):
    vehicles, bookings, crew = workload(scale)
    event = dict(type='storm', duration_h=2)
    timings = []
    if memory:
        tracemalloc.start()
    for _ in range(repeats):
        start = time.perf_counter()
        impact = compute_cascade(vehicles, bookings, crew, event)
        analyzed = time.perf_counter()
        options = generate_options(impact, event, vehicles)
        end = time.perf_counter()
        timings.append((analyzed-start, end-analyzed, end-start))
    if memory:
        print('Peak traced bytes excluding input', tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    print('Bookings', len(bookings), 'median ms (impact, options, total)',
          [round(statistics.median(col)*1000, 2) for col in zip(*timings)], file=sys.stderr)
    print('Output', hashlib.sha256(json.dumps([impact,options],sort_keys=True).encode()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--scale', type=int, default=10)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--memory', action='store_true')
    args = parser.parse_args()
    run(args.scale, args.repeats, args.memory)
