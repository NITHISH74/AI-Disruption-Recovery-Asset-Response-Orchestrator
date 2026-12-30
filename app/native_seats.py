"""Optional PyO3 seat allocation adapter. Python owns planning inputs and outputs."""
from collections import defaultdict

try:
    from _syncria_native import SeatAllocator
except ImportError:
    SeatAllocator = None


class NativeSeats:
    def __init__(self, inventory):
        self.inventory = inventory
        self.keys = list(inventory.services)
        self.ids = {key: index for index, key in enumerate(self.keys)}
        labels = {}

        def label(value):
            return labels.setdefault(value, len(labels))

        services = [(inventory.dep[key], inventory.arr[key],
                     max(0, service['available_seats']),
                     label(service['origin']), label(service['destination']), label(service['mode']),
                     key in inventory.unknown_arrival, service.get('status') == 'canceled')
                    for key, service in inventory.services.items()]
        self.routes = {key: index for index, key in enumerate(inventory.routes)}
        routes = [[self.ids[key] for key in route] for route in inventory.routes.values()]
        self.allocator = SeatAllocator(services, routes)
        self.previous = None

    def allocate(self, ordered, canceled, delays, fastest):
        inv = self.inventory
        masks = [key in canceled for key in self.keys]
        pools = [[] for _ in self.keys]
        cursors = {}
        for key in canceled:
            service = inv.services[key]
            mode = service['mode']
            modes = [mode]
            if inv.rules.allow_cross_mode:
                modes.append('train' if mode == 'flight' else 'flight')
            for alternative in modes:
                route = (service['origin'], service['destination'], alternative)
                if route in self.routes:
                    cursor = (route, inv.dep[key], mode)
                    pools[self.ids[key]].append(
                        (self.routes[route], cursors.setdefault(cursor, len(cursors)), alternative != mode))
        if self.previous is not ordered:
            self.bookings = [(self.ids[b['vehicle_id']], self.ids.get(b.get('connecting_vehicle_id')))
                             for b in ordered]
            self.previous = ordered
        result = self.allocator.allocate(
            self.bookings, pools, masks, [delays.get(key, 0) for key in self.keys], len(cursors),
            inv.rules.max_wait_hours * 3600, inv.rules.mode_change_min * 60,
            inv.rules.min_connection_min * 60, fastest)
        manifest = defaultdict(list)
        for booking, target in result:
            manifest[self.keys[target]].append(ordered[booking]['booking_id'])
        return manifest
