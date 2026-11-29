# NS Reisadvies — Home Assistant integration

Custom Home Assistant integration that exposes NS travel advice as live
sensors plus a companion Lovelace card with favourites, auto-pin time
slots, train composition, and an opt-in live train map.

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
![GitHub release](https://img.shields.io/github/v/release/Meppies/ha-ns-reisadvies?display_name=tag)
[![Quality scale](https://img.shields.io/badge/quality--scale-platinum-e5e4e2.svg)](https://developers.home-assistant.io/docs/core/integration-quality-scale)
[![Validate](https://github.com/Meppies/ha-ns-reisadvies/actions/workflows/validate.yml/badge.svg)](https://github.com/Meppies/ha-ns-reisadvies/actions/workflows/validate.yml)

![Two routes on a dashboard, each trip with its train units shown](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/dashboard.png)

## What you get

- **One hub, many routes.** Add the integration once, then add as many
  routes (subentries) as you like — Hilversum → Duivendrecht,
  Duivendrecht → Hilversum, Aachen Hbf → Hilversum, etc. Each route is
  one sensor. Migrating from the old "one entry per route" layout is
  automatic and keeps your existing entity_ids stable.
- **689 stations** across NL, B, D, F and GB. Type-to-filter combo
  picker.
- **Trip data** per sensor: planned/actual times, delays, platforms,
  transfers, occupancy, cancellations, intermediate stops, walking
  legs.
- **Favourite trips** ("hartjes") — pin a specific train so it stays
  visible on the card across HA restarts. Configurable retention window
  with server-side TTL (no orphan favourites left behind).
- **Auto-pin time slots** in the card editor: pick a time + days,
  the closest matching trip is pinned automatically every day.
- **Train composition** (opt-in): adds carriage count + rolling-stock
  type + carriage images per leg. Pulled from NS' Journey API; turn it
  off to save quota.
- **Check-out / check-in hint** rendered between legs whenever an
  operator change forces a new check.
- **Live train map** (opt-in): tap a small icon under the departure
  platform to open a modal with the train's real GPS position, its
  whole run, the stops, and a yellow / blue split that follows the
  train's progress. Stations the train passes without stopping shape
  the line but carry no marker, so a direct intercity does not appear
  to call at every village on the way. Positions come from NS's own live vehicle feed,
  with ProRail's public OBIS feed (the one [treinposities.nl][trnp]
  uses) as a second source; when neither has a fix the train is
  placed along its run from the times NS reports at each stop, so the
  marker is never simply missing. The whole NL rail network is cached
  weekly and rendered as a dim base layer; the route polyline is
  snapped onto actual tracks via A* over the rail graph. The base map
  is Home Assistant's own `ha-map`, so it uses whatever map HA ships
  and follows the light or dark theme.
- **Progress on the card itself**: the vertical line of a journey is
  drawn in two colours, yellow for the stretch already travelled and
  blue for what is left, with the boundary where the train is — part
  way between two stations while it runs between them, and on the
  station while it stands there. Unfold the intermediate stops and
  each one gets its own dot and turns as the train leaves it behind.
  The boundary follows the train's live position where there is one,
  not the timetable: NS publishes a time for every station including
  the ones still ahead, so a train running late would otherwise
  colour a station it has not reached. The same two colours as the
  live map, so the card and the map read the same way.
- **Companion Lovelace card** auto-registers as a Lovelace resource —
  no manual `resources:` editing.
- **Search card** for looking a journey up on the spot: two stations,
  optionally one to travel via, a time, a train-type filter, and the
  answer in the same timeline as the ordinary card. No route needed,
  nothing stored.
- **Dienstkaartje** (opt-in): railway staff who publish their own
  shift on [dienstkaartje.nl](https://dienstkaartje.nl) appear under
  the train they are working, on a card of their own and as sensors.
- **Disruptions**: what NS says is wrong with the railway — unplanned
  disruptions, engineering works and calamity announcements — as a
  card that shows the affected stretch on a map, and as sensors: one
  per route counting what touches that journey, and one for the
  country as a whole.
- **Favourites on the map** (opt-in): with *Show favourites on the map*
  switched on, every route gets a GPS `device_tracker` that follows the
  favourite you are travelling on, so the train appears on Home
  Assistant's map and can drive zone automations. The entity is named
  after the route, so the id you put in an automation still means the
  same thing tomorrow; which trip it is following is an attribute. It
  moves along with you at a transfer, and the train is followed for as
  long as its own run lasts — so you can watch it approach your
  departure station and carry on after you get out.

[trnp]: https://treinposities.nl/

## Screenshots

Taken on Home Assistant 2026.11 with live NS data. The interface is in
Dutch because the demo instance runs in Dutch; the integration follows
your own language.

**Two routes on a dashboard.** "Naar huis" uses a filter: weekdays,
17:30 ±90 minutes, intercities only. With *Fetch train composition*
switched on, every trip shows its train units.

![Dashboard with two route cards](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/dashboard.png)

**Live train map.** Tap *Live kaart* on a trip to follow the train.

![Live map following IC 3067](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/live-map.png)

**Setting up.** Enter your NS API key and your first route.

![Setup form](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/setup.png)

**Adding a route.** Each extra route is added from the integration
page, with optional days, time window and train types.

![Add-route form](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/route.png)

**One hub, many routes.**

![Integration page with two routes](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/integration.png)

**Options.** The API key is masked; composition and the live map are
switched on here.

![Options form](https://raw.githubusercontent.com/Meppies/ha-ns-reisadvies/main/docs/images/options.png)

## Installation

### Via the Marketplace (Home Assistant 2026.11 and later)

Since Home Assistant 2026.11, HACS is built in as the **Marketplace**. This
button opens the repository in your own Marketplace and offers to add it:

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Meppies&repository=ha-ns-reisadvies&category=integration)

Or by hand:

1. *Settings → Marketplace → ⋮ → Custom repositories*. Adding a custom
   repository needs the GitHub connection the Marketplace asks for.
2. Add `https://github.com/Meppies/ha-ns-reisadvies`, type *Integration*.
3. Open **NS Reisadvies** and install it. A first install needs no restart.
4. *Settings → Devices & services → Add integration → NS Reisadvies*, or:

   [![Open your Home Assistant instance and start setting up NS Reisadvies.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ns_reisadvies)

Updates need a restart; the Marketplace raises a repair with a restart
button when one is due.

### Via HACS (Home Assistant before 2026.11)

1. Open HACS in Home Assistant.
2. *Integrations → ⋮ → Custom repositories*.
3. Add `https://github.com/Meppies/ha-ns-reisadvies`, category
   *Integration*.
4. Find **NS Reisadvies** in the list, click *Download*.
5. Restart Home Assistant.
6. *Settings → Devices & services → Add integration → NS Reisadvies*.

### Manual

1. Copy `custom_components/ns_reisadvies/` into your
   `<config>/custom_components/` folder.
2. Restart Home Assistant.
3. Add the integration via *Settings → Devices & services*.

## Uninstalling

1. *Settings → Devices & services → NS Reisadvies → ⋮ → Delete*. This
   removes the hub entry, every route subentry, every sensor created
   by the integration and the per-route favourite-trip storage files.
2. *Settings → Marketplace → NS Reisadvies → ⋮ → Remove* (or, before
   Home Assistant 2026.11, *HACS → Integrations → NS Reisadvies → ⋮ →
   Remove*) to delete `custom_components/ns_reisadvies/` from disk.
3. Optional clean-up: open *Settings → Dashboards → Resources* and
   remove the `/ns_reisadvies/ns-reisadvies-card.js` resource if it
   still appears (newer HA versions clean it up automatically when
   the integration is removed).
4. Restart Home Assistant.

The persistent storage files
(`.storage/ns_reisadvies_tracked_trips_*` and the cached
`rail.geojson` inside the integration's `www/` folder) are removed
when steps 1 and 2 complete — no manual file deletion is needed.

## Configuration

You'll need a free NS API key (subscription **Ns-App**):
<https://apiportal.ns.nl/>. The same key drives every route, so you
only enter it once.

When adding the integration:

| Field            | Description                              |
|------------------|------------------------------------------|
| API key          | Your NS API key.                         |
| Vertrekstation   | First route's departure station.         |
| Aankomststation  | First route's arrival station.           |

Add more routes later via the integration tile (*Add route*).

### Hub-wide options

Re-open *Configure* on the integration tile to tweak:

| Option                       | Default | Description                                                                                  |
|------------------------------|---------|----------------------------------------------------------------------------------------------|
| `api_key`                    | —       | Replace if revoked.                                                                          |
| `scan_interval_minuten`      | 5       | How often the integration polls NS for trip data (1–60 min).                                 |
| `fav_hours`                  | 6       | TTL for pinned favourites (0 = no expiry).                                                   |
| `fetch_composition`          | off     | Adds an extra NS API call per unique train per refresh to fetch carriages + rolling stock.   |
| `live_train_map`             | off     | Shows the live-map icon under each leg in the card.                                          |
| `live_map_refresh_seconds`   | 10      | Polling cadence while the live map modal is open (5–60 s).                                   |
| `track_favourites_on_map`    | off     | Publishes a GPS `device_tracker` per pinned favourite for the map and zone automations.      |
| `favourite_track_seconds`    | 30      | Position cadence for pinned favourites while their train runs (15–120 s).                    |
| `live_sensors`               | on      | Live automation sensors (speed, next station, progress…) for each route's focus trip.        |
| `dienstkaartje`              | off     | Follows railway staff who publish their own shift on dienstkaartje.nl.                       |
| `dienstkaartje_users`        | —       | The usernames to follow, separated by commas; at most ten. `name:role` adds your own label.  |

### Favourites on the map

Switch on **Show favourites on the map** in the integration options.
Each route then gets one tracker, named after the route:

```
device_tracker.ns_favourite_werk
```

It follows whichever favourite on that route is being travelled: a trip
already under way wins over one that has not left yet, and between two
trips in the same state the earliest departure does. For a trip with a
transfer it follows whichever train you are on at that moment.

The tracker reports a position for as long as the train itself is
running (v2.21.0). A train normally starts well before the station you
board at and keeps going after you get out, and both are worth seeing,
so the train's own run decides rather than your travel window. Outside
that run, and outside a few hours around the trip altogether, it has no
coordinates — it does not sit on the map pretending to be somewhere. The
entity itself stays available between trips, so an automation pointed at
it keeps working overnight instead of going unavailable every evening.

`en_route` is still about you: it is on while you are on board.
`train_running` is about the train, and comes on earlier.

Attributes you can branch on: `phase` (`upcoming` / `en_route` /
`arrived`), `en_route`, `train_running`, `favourite_ctx` (the trip being
followed),
`pinned_favourites`, `train_number`, `train_type`, `operator`,
`leg_origin`, `leg_destination`, `direction`, `planned_departure`,
`planned_arrival`, `trip_origin`, `trip_destination`, plus `speed`,
`heading`, `near_station` and `position_fresh` while a fix is available.

Zones work the way they do for any GPS tracker. Draw a zone around a
station (or your street) and trigger on it:

```yaml
automation:
  - alias: "Porch light on when my train reaches Hilversum"
    triggers:
      - trigger: zone
        entity_id: device_tracker.ns_favourite_werk
        zone: zone.hilversum_station
        event: enter
    actions:
      - action: light.turn_on
        target:
          entity_id: light.porch
```

Two things worth knowing when sizing a zone: the position is refreshed
every `favourite_track_seconds` (30 by default), and an intercity covers
roughly a kilometre in that time. A zone with a radius under a kilometre
can therefore be stepped over between two fixes — either make the zone
larger or lower the interval.

### Per-route configuration

Each route (subentry) can be reconfigured (change from/to, name, or
filters) or removed from the integration tile. Sensor entity_ids stay
stable thanks to deterministic unique_ids.

#### Optional route name (v2.15.0)

A route can carry an optional **name**. When set:

- the sensor's friendly name becomes that name (e.g. *Werk*) instead of
  *Hilversum → Duivendrecht*;
- the entity_id slug is derived from the name (`sensor.ns_werk` instead
  of `sensor.ns_hilversum_duivendrecht`);
- you may have **multiple routes between the same stations** as long
  as their names differ — useful for combining one route per filter
  (for example: a *Werk* route filtered to Mon–Fri 08:00 ±60 min, plus
  a *Weekend* route on the same stations with no filter).

Leave the field blank to keep the v2.13.x / v2.14.x default behaviour
(name = `<from> → <to>`, entity_id = `sensor.ns_<from>_<to>`).

#### Optional per-route trip filters (v2.14.0)

Each route can be pinned to specific weekdays, a time of day with a
margin window (0–360 min in 15-min steps), or a single date. Filters
are combinable; leaving them blank keeps the default *next trip from
now* behaviour. Filters are exposed inside the route form under a
collapsible **Optional filters** section.

#### Train types (v2.19.0)

A route can be limited to one or more NS train categories, in the same
**Optional filters** section as the weekday and time filters:

```
Train types: Intercity (IC), Intercity direct (ICD)
```

A trip survives only when **every** train you would board is one of the
chosen types. With Intercity and Intercity direct selected, a trip that
also needs a sprinter is dropped, because you would still have to take
that sprinter. Walking legs and transfers are ignored. Leave the field
empty to allow every type.

Two things the filter deliberately does not do. It never removes a
pinned favourite, whatever it runs on — a favourite was pinned on
purpose. And it never silently leaves you with one row: NS answers a
search with a handful of trips, so when too few survive the filter the
route searches again from just after the last trip it has, at most
twice per refresh, and only while the filter is set.

The picker lists the common codes and accepts typed ones, because the
regional operators use codes of their own and NS adds new ones without
notice. To find out which codes a route actually runs, read the sensor
attribute `available_train_types` — it reports every code seen in the
last fetch, before filtering. The active selection is on the sensor as
`filter_train_types`.

### Delay and next-train sensors

Every route device carries two more sensors next to the trips sensor.
Both read the route's filtered trips, so a train-type or time filter
applies to them too.

- **Delay**: the delay of the next train in
  minutes, `0` when it runs on time.
- **Next train**: that train as one short
  line for a tile or a small screen, such as `IC 08:09 +4, platform 5`,
  or `IC 08:09 cancelled`. A `!` after the platform means it changed.
  The words follow Home Assistant's language (Dutch or English), and the
  line uses plain ASCII so it shows on displays with a limited font.

Both carry the same attributes: `train` (`IC 1522`), `planned`,
`expected` (`HH:MM`), `track`, `track_changed` and `status` (`on_time`,
`delayed` or `cancelled`). Their entity ids sit beside the route's trips
sensor and follow its name, so a route called *Werk* gives
`sensor.ns_werk`, `sensor.ns_werk_delay` and `sensor.ns_werk_next_train`
whatever language Home Assistant runs in. The route's device page lists
them. The example under [Examples](#examples) triggers on `status`.

### Sensors and events for automations

Each route also describes **one trip** in detail — its *focus*: the
trip you pinned as a favourite when there is one still to come or
under way, and otherwise simply the next departure. One trip, so an
automation can ask one question and get one answer: "which platform",
"is it cancelled", "where is it now".

The ones most people want are **on** straight away; the rest are
created **disabled** and can be switched on from the entity's
settings with one click. A route called *Werk* gives:

| Entity                                          | On  | What it says                                                        |
|-------------------------------------------------|-----|---------------------------------------------------------------------|
| `sensor.ns_werk_departure`                      | yes | Expected departure (timestamp), with the train and delay as attributes |
| `sensor.ns_werk_arrival`                        | yes | Expected arrival at the end of the journey (timestamp)              |
| `sensor.ns_werk_platform`                       | yes | Departure platform                                                  |
| `sensor.ns_werk_arrival_platform`               | yes | Arrival platform where you get off — handy when someone picks you up |
| `sensor.ns_werk_following_departure`            | yes | When the train after yours leaves, if you miss it (timestamp)      |
| `sensor.ns_werk_last_departure`                 | yes | The last train of the day on this route (timestamp)                 |
| `sensor.ns_werk_leave_at` *(with a travel time)*| yes | When to leave for the station (timestamp)                           |
| `binary_sensor.ns_werk_time_to_leave` *(with a travel time)* | yes | On from that moment until the train leaves                |
| `binary_sensor.ns_werk_transfer_at_risk`        | yes | A delay has left less than two minutes to change trains             |
| `binary_sensor.ns_werk_shorter_train` *(with composition)* | yes | Fewer carriages than NS planned, at the stop where you board |
| `binary_sensor.ns_werk_cancelled`               | yes | The train will not run                                              |
| `binary_sensor.ns_werk_platform_changed`        | yes | The platform differs from the planned one                           |
| `binary_sensor.ns_werk_route_disruption`        | yes | There is a disruption or engineering work on this journey           |
| `binary_sensor.ns_werk_trip_affected`           | yes | A disruption or engineering work lies on *your* trip's stations while you travel |
| `binary_sensor.ns_werk_alternative_transport`   | yes | NS runs replacement transport (buses) on this journey now           |
| `binary_sensor.ns_werk_works_this_week`         | yes | Engineering works on this journey within the next seven days        |
| `sensor.ns_werk_next_works_start`               | yes | When the next engineering works on this journey begin (timestamp)   |
| `sensor.ns_werk_disruption_expected_end`        | yes | When NS expects the disruption on this journey to be over (timestamp) |
| `sensor.ns_werk_extra_travel_minutes`           | yes | NS's extra travel time as a number of minutes                       |
| `sensor.ns_werk_disruption_impact`              | yes | How serious NS rates it, 1 (least) to 5                             |
| `sensor.ns_werk_next_station` *(live)*          | yes | Where the train stops next                                          |
| `sensor.ns_werk_speed` *(live)*                 | yes | Speed in km/h                                                       |
| `sensor.ns_werk_progress` *(live)*              | yes | How far along your own stretch the train is, 0–100 %                |
| `binary_sensor.ns_werk_at_station` *(live)*     | yes | Standing at a station (which one is an attribute)                   |
| `event.ns_werk_journey`                         | yes | What just happened — see below                                      |
| `sensor.ns_werk_planned_departure`              | no  | Timetable departure (timestamp)                                     |
| `sensor.ns_werk_minutes_to_departure`           | no  | A countdown in minutes, updated every minute                        |
| `sensor.ns_werk_travel_time`                    | no  | Journey time in minutes                                             |
| `sensor.ns_werk_transfers`                      | no  | Number of changes                                                   |
| `sensor.ns_werk_train_type`                     | no  | Intercity, Sprinter, …                                              |
| `sensor.ns_werk_crowd`                          | no  | Expected crowding: `low`, `medium`, `high`                          |
| `sensor.ns_werk_carriages`                      | no  | Number of carriages (needs *Fetch train composition*)               |
| `sensor.ns_werk_current_station` *(live)*       | no  | The station it is at, if any                                        |
| `sensor.ns_werk_heading` *(live)*               | no  | Compass heading in degrees                                          |
| `sensor.ns_werk_remaining_distance` *(live)*    | no  | Kilometres to your stop along the line                              |
| `binary_sensor.ns_werk_delayed`                 | no  | Leaving later than planned                                          |
| `binary_sensor.ns_werk_arrival_platform_changed`| no  | You arrive on another platform than planned                         |
| `sensor.ns_werk_transfer_margin`                | no  | Minutes left to change trains (all transfers in an attribute)       |
| `binary_sensor.ns_werk_moving` *(live)*         | no  | Faster than walking pace                                            |
| `sensor.ns_werk_unplanned_disruptions`          | no  | Number of unplanned disruptions on the journey                      |
| `sensor.ns_werk_engineering_works`              | no  | Number of engineering works on the journey                          |
| `sensor.ns_werk_extra_travel_time`              | no  | NS's estimate of the extra time, such as `+30 min`                  |
| `sensor.ns_werk_next_works_end`                 | no  | When the next engineering works end (timestamp)                     |
| `sensor.ns_werk_disruption_start`               | no  | When the disruption on this journey began (timestamp)               |
| `sensor.ns_werk_disruption_phase`               | no  | NS's phase of the disruption, in NS's own words (`phase_id` attribute) |

And for the whole installation: `binary_sensor.ns_calamity`, on while
NS has a calamity announcement out anywhere in the country, plus
`sensor.ns_unplanned_disruptions`, `sensor.ns_engineering_works` and
`sensor.ns_calamities`, the national count of each kind.

**Disruptions ahead and against your trip.** NS announces engineering
works well ahead. Once an hour the integration reads that list too and
keeps what starts within two weeks on your journey's stations, so
*next works start* and *works this week* know about next weekend
before it begins. *My trip affected* compares every disruption and
planned work with the focus trip: the same stations **and** the time
you travel, so works next weekend do not switch it on for today's
train. A calamity has no stations to compare with and keeps its own
national sensor. The attributes say what, the advice and the extra
time.

**Time to get to the station.** Each route can carry how many minutes
it takes you to reach the departure station — on foot, by bike, bus or
car; set it in the route's settings. With it, the route gets *leave
at* and *time to leave*, both worked out from the **expected**
departure, so when the train is four minutes late you get four
minutes back. Leave it at 0 and those two entities are not created.

**The last train of the day** is one planner request — "arrive by"
four in the morning, because NS's day runs past midnight — made at
most once an hour and only while that sensor is enabled. The route's
train-type filter applies, so a route kept to intercities gets the
last intercity.

**Shorter train** compares the stock NS planned with the stock it runs
at the stop where you board — trains are split and joined along their
run — and needs *Fetch train composition* to be on.

**Live** sensors come from NS's own vehicle feed and the train's run.
They follow the focus train from half an hour before it leaves until
a few minutes after it arrives, so you see it approach your platform
as well. NS is asked at most once a minute, only inside that window,
and only while at least one live entity is enabled — disable them all,
or switch off *Live sensors* in the options, and nothing is asked.
Outside the window they read *unknown*, which is the truth.

**Events.** `event.ns_werk_journey` records each thing that happens
to the focus trip or its line, and the same thing is fired on the
event bus as `ns_reisadvies_event`. The `event_type` is one of
`platform_changed`, `delay_changed`, `cancelled`, `departed`,
`arrived`, `disruption_started`, `disruption_ended`,
`disruption_updated` (the expected end or NS's phase changed),
`works_announced` (new engineering works on your journey) or
`trip_affected` (your trip just became affected), and the event
carries the train, the stations and what changed (`platform` and
`previous_platform`, `delay` and `previous_delay`, …). Old and new
are only compared for the *same* trip, so the focus moving on to the
next train is never reported as a change. `departed` and `arrived`
come from where the train actually is when the live sensors are on,
and from the clock when they are not; `arrived` needs a pinned
favourite, because without one the focus has already moved on to the
next departure by then. Nothing is fired for what happened while
Home Assistant was not running.

```yaml
automation:
  - alias: "My platform changed"
    # An event entity's state is the time of its last event, so trigger
    # on any change and look at the type: triggering on the attribute
    # alone would miss a second platform change in a row.
    triggers:
      - trigger: state
        entity_id: event.ns_werk_journey
    conditions:
      - condition: state
        entity_id: event.ns_werk_journey
        attribute: event_type
        state: platform_changed
    actions:
      - action: notify.mobile_app_telefoon
        data:
          message: >-
            {{ state_attr('event.ns_werk_journey', 'train') }} now leaves from
            platform {{ state_attr('event.ns_werk_journey', 'platform') }}.

  - alias: "Put the kettle on ten minutes before I get home"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.ns_werk_progress
        above: 80
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.waterkoker

  - alias: "Tell me when my train has left without me"
    triggers:
      - trigger: event
        event_type: ns_reisadvies_event
        event_data:
          type: departed
          route: "Hilversum → Amersfoort Centraal"
    conditions:
      - condition: state
        entity_id: person.jeroen
        state: home
    actions:
      - action: notify.mobile_app_telefoon
        data:
          message: "{{ trigger.event.data.train }} has just left."

  - alias: "Engineering works on my line tomorrow"
    triggers:
      - trigger: time_pattern
        hours: "20"
        minutes: "0"
    conditions:
      - condition: template
        value_template: >-
          {% set start = states('sensor.ns_werk_next_works_start') | as_datetime %}
          {{ start is not none and start.date() == (now() + timedelta(days=1)).date() }}
    actions:
      - action: notify.mobile_app_telefoon
        data:
          title: "{{ state_attr('sensor.ns_werk_next_works_start', 'title') }}"
          message: "{{ state_attr('sensor.ns_werk_next_works_start', 'period') }}"

  - alias: "My train is caught by a disruption"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ns_werk_trip_affected
        to: "on"
    actions:
      - action: notify.mobile_app_telefoon
        data:
          title: "{{ state_attr('binary_sensor.ns_werk_trip_affected', 'title') }}"
          message: >-
            {{ state_attr('binary_sensor.ns_werk_trip_affected', 'advices') | join(' ') }}

  - alias: "More than a quarter of an hour extra"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.ns_werk_extra_travel_minutes
        above: 15
    actions:
      - action: notify.mobile_app_telefoon
        data:
          message: >-
            Allow {{ states('sensor.ns_werk_extra_travel_minutes') }} minutes extra;
            expected to be over at
            {{ as_timestamp(states('sensor.ns_werk_disruption_expected_end')) | timestamp_custom('%H:%M') }}.
```

## Lovelace card

The card auto-registers via Lovelace resources. Add it to your
dashboard with *Add card → Custom: NS Reisadvies*. Card config
options (set via the visual editor or YAML):

| Key                       | Description                                          |
|---------------------------|------------------------------------------------------|
| `entity`                  | Required. The `sensor.ns_*` entity to display.       |
| `title`                   | Card title.                                          |
| `max_rows`                | Number of trips to show (1–15).                      |
| `scale`                   | Font scale percentage (50–150).                      |
| `fav_hours`               | Local TTL hint (mirrors the integration option).     |
| `fav_slots`               | Number of auto-favourite time slots.                 |
| `auto_hour_<i>`           | "HH" for slot `i`.                                   |
| `auto_min_<i>`            | "MM" for slot `i`.                                   |
| `auto_days_<i>`           | Comma-separated weekdays, Sun=0..Sat=6.              |
| `auto_name_<i>`           | Display name for slot `i`.                           |

### Search card

A second card for looking a journey up on the spot — on a platform,
or when someone asks how to get somewhere. *Add card → Custom: NS
Reisadvies — search*. It needs no entity and no route: type two
stations, press search, and the answer is rendered in the same
timeline as the ordinary card, with the same stops and the same
live-map button.

The station names complete from the list that ships with the
integration, so typing stays instant and costs NS nothing. A search
stores nothing on the server — no route, no favourite, no sensor —
and the last five searches are remembered in that browser alone, as
buttons above the form.

The visual editor sets the title, the number of trips and the font
scale. The keys below it are YAML-only: the card is a search box, so
the stations are typed there rather than configured.

| Key            | Description                                                    |
|----------------|----------------------------------------------------------------|
| `title`        | Card title.                                                    |
| `max_rows`     | Number of trips to show (1–15).                                 |
| `scale`        | Font scale percentage (50–150).                                 |
| `from`         | YAML only. Pre-filled departure station.                        |
| `to`           | YAML only. Pre-filled arrival station.                          |
| `via`          | YAML only. Pre-filled station to travel via.                    |
| `train_types`  | YAML only. Pre-selected train types, e.g. `["IC", "SPR"]`.      |
| `auto_search`  | YAML only. Search straight away when `from` and `to` are set.   |

```yaml
type: custom:ns-reisadvies-search-card
title: Waar wil je heen?
from: Duivendrecht
auto_search: false
```

Next to the two stations it takes a station to travel via, a choice
between leaving now, leaving at a time or arriving by one, and a
filter on train types. The swap button turns the journey around for
the way back.

With *Fetch train composition* switched on in the integration options,
a search result shows the carriages the same way a route's own card
does. It costs one extra NS call per train in the answer, and trains a
route refresh has already looked up that interval cost nothing.

### Disruptions card

*Add card → Custom: NS Reisadvies — disruptions*. It lists what NS is
publishing: an unplanned **disruption**, planned **engineering work**,
or a **calamity** — an announcement rather than a stretch of line.
Which kinds a card shows is chosen when you add it, so a dashboard can
carry one card for "my routes, anything" beside one for "the whole
country, calamities only".

Each entry shows the situation in NS's own words, the period, how much
longer the journey takes and what to do instead. *Where* draws the
affected stretch on a map, following the rails between the stations NS
names. One disruption can name two separate stretches — "Zwolle -
Emmen and Almelo - Hardenberg" — and those are drawn as two lines
rather than one line joining them across country. A calamity has no
stretch and therefore no map button.

NS writes these texts itself, in Dutch and in English, and the card
asks for them in the language of whoever is looking at it: set Home
Assistant to English and the situation, the cause, the period and the
advice come back in English. Those two are all NS publishes, and it
answers a language it does not know in Dutch, so every other language
is asked in English instead — a German or French dashboard reads the
English rather than the Dutch. The odd piece of free-text advice is
Dutch even in the English feed; that is NS's own gap, not a missing
translation here. The sensors use the installation's language, since
an attribute has only one reader.

| Key         | Description                                                       |
|-------------|-------------------------------------------------------------------|
| `title`     | Card title.                                                       |
| `types`     | Any of `DISRUPTION`, `MAINTENANCE`, `CALAMITY`.                   |
| `scope`     | `all`, `routes` (only what touches your routes) or `stations`.    |
| `stations`  | Station names, when `scope` is `stations`.                        |
| `max_rows`  | How many to list.                                                 |

```yaml
type: custom:ns-reisadvies-disruptions-card
title: Storingen op mijn route
types: [DISRUPTION, CALAMITY]
scope: routes
```

### Disruption sensors

With **Follow disruptions** on (the default), every route gets a
sensor counting the disruptions that touch it, and the installation
gets one for the country:

```
sensor.ns_werk_disruptions        # 0, 1, 2 …
sensor.ns_disruptions             # all of them, nationwide
```

A disruption counts for a route when one of the stations on the
stretch NS names is a station that route's journeys call at or pass
through — not just the two ends, because the trouble is usually in
between. A calamity has no stations of its own and counts for every
route, which is what NS publishes them for.

Attributes: `titles`, `types`, `ids`, `summary`, `title`, `type`,
`cause`, `expected_until`, `advices`, `stations`, `worst_impact` and
the full `disruptions` list. The national sensor adds a count per kind
(`disruption`, `maintenance`, `calamity`).

```yaml
automation:
  - alias: "Tell me when my line is in trouble"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.ns_werk_disruptions
        above: 0
    actions:
      - action: notify.mobile_app_telefoon
        data:
          title: "{{ state_attr('sensor.ns_werk_disruptions', 'title') }}"
          message: "{{ state_attr('sensor.ns_werk_disruptions', 'summary') }}"
```

## Dienstkaartje — the people working the train

> **Not switched on yet.** The code ships with this release and does
> not run: the option is absent from the integration settings, an
> option set by hand is ignored, the card is not in the card picker
> (and says so if one is already on a dashboard), and the button on a
> journey stays hidden. Nothing here contacts dienstkaartje.nl.
> It is somebody's hobby server with no published terms, so its author
> has been asked whether this use is welcome first. When the answer
> comes, two mirrored constants flip: `DIENSTKAARTJE_AVAILABLE` in
> `const.py` and the same name at the top of the card's JavaScript.

[dienstkaartje.nl](https://dienstkaartje.nl) is a project by Dutchbeard
where railway staff publish the shift they are working themselves:
which trains, between which stations, at what times. Nothing there is
scraped from a roster — every profile belongs to the person it is
about, and three switches on it decide what a stranger sees. This
integration reads exactly that and no more:

- a profile that is not public, or has a password, is not read at all;
- with **train numbers** hidden, no train is shown and nobody can be
  matched to a train;
- with **times** hidden, a shift is shown without times rather than
  guessed at.

Switch on **Follow railway staff (Dienstkaartje)** in the integration
options and list the usernames to follow, separated by commas. Only
those names are ever looked up on a refresh — one request each — and
the whole feature is off until you do.

The site knows a username, a picture and a shift; it publishes no
roles, so neither does this integration guess at one. If you want to
see who is the driver and who the conductor, write your own label
after a colon:

```text
machinist_jan:machinist, lies:conducteur, kees
```

That label is yours: it is shown as written, in the chip and on the
card. The picture beside the name is theirs — the avatar from their
Dienstkaartje profile — with a small badge for the role you gave
them; without a picture the role's own icon takes its place, and
without a label either it is a neutral badge. People found by the
button rather than followed have no label, since nobody wrote one for
them.

```yaml
type: custom:ns-reisadvies-dienstkaartje-card
title: Dienstkaartje
only_on_shift: false   # true hides whoever is not working today
```

The card lists each person you follow with their shift and the trains
in it, each with a small map button: that opens the ordinary live
train map for that train — the whole run from NS, snapped to the
ProRail network, with the train's real position on it. Dienstkaartje
is asked for nothing beyond the train number; it would hand over the
route of a leg as a few hundred coordinate pairs, and there is no
reason to take it. Alongside the card:

- **In the route and search cards**, the people you follow appear as a
  chip under the train they are on.
- **The button beside the heart** asks the other question: who, of
  everyone with a shift right now, is on *this* train. That one is not
  part of a refresh — it walks the site's "on a shift" list and asks
  after each person — so it runs only when pressed, and the answer is
  shared for five minutes.
- **One sensor per person followed**, `sensor.ns_dienstkaartje_<name>`,
  with the train being worked as the state (`idle` between trains,
  `off_duty` without a shift) and the shift in the attributes.

```yaml
automation:
  - alias: "Dad is on his way home"
    triggers:
      - trigger: state
        entity_id: sensor.ns_dienstkaartje_machinist_jan
        to: "1537"
    actions:
      - action: notify.mobile_app_telefoon
        data:
          message: "Jan is driving IC 1537."
```

Being a good guest is part of the design: the answers are cached (two
minutes per person, five for the sweep), the follow list is capped at
ten, and an HTTP 429 stops every request to the site for fifteen
minutes rather than being retried.

## Services

The integration exposes three services. The first two are entity-services
(target a specific `sensor.ns_*` entity); the third operates on the
integration globally.

### `ns_reisadvies.track_trip`

Pin a trip on the targeted route's sensor so it stays visible across
refreshes even after NS drops it from the regular `/v3/trips` window.
Pinned trips survive a Home Assistant restart and expire automatically
after `Favourite retention (hours)` (default 6h after the trip's planned
departure).

| Field        | Required | Description                                                                                                  |
|--------------|----------|--------------------------------------------------------------------------------------------------------------|
| `ctx_recon`  | yes      | The `ctxRecon` string from the trip you want to pin. Lovelace card surfaces this via its "pin" action.       |

Service-call example (Developer Tools → Services):

```yaml
service: ns_reisadvies.track_trip
target:
  entity_id: sensor.ns_amsterdam_centraal_to_utrecht_centraal
data:
  ctx_recon: "TgIIBg9TVw=="
```

### `ns_reisadvies.untrack_trip`

Remove a previously pinned trip from the route's favourites list. Idempotent —
calling with an unknown `ctx_recon` is a no-op.

| Field        | Required | Description                                                            |
|--------------|----------|------------------------------------------------------------------------|
| `ctx_recon`  | yes      | The `ctxRecon` of the trip to unpin. Must match the value used to pin. |

```yaml
service: ns_reisadvies.untrack_trip
target:
  entity_id: sensor.ns_amsterdam_centraal_to_utrecht_centraal
data:
  ctx_recon: "TgIIBg9TVw=="
```

### `ns_reisadvies.refresh_rail_cache`

Force a fresh download of the ProRail rail-network GeoJSON used by the
live train map. Use this if the live map renders straight-line routes
between stations — that typically means the cache file is missing or
stale because a previous scheduled refresh failed. The integration
normally rebuilds the cache once a week.

No fields. No target — operates on the hub.

```yaml
service: ns_reisadvies.refresh_rail_cache
```

## Supported functions

Each route (subentry) under the hub creates exactly one entity:

- **`sensor.ns_<slug>`** — primary entity. The slug is `<from>_<to>`
  for unnamed routes, or `<route_name>` when a custom name is set.
  State is the planned departure of the next upcoming trip;
  `extra_state_attributes` carries the full trips list (for the card),
  the list of pinned favourites, the route components (`route_name`,
  `from_station`, `to_station`), and the hub-wide
  `live_train_map_enabled` / `live_map_refresh_seconds` flags.

The integration also exposes:

- **`ns_reisadvies.track_trip`** and **`ns_reisadvies.untrack_trip`**
  service actions to pin / unpin a trip by `ctx_recon`. Used by the
  Lovelace card's heart icon — you usually do not call these
  directly.
- **WebSocket commands** `ns_reisadvies/track_train_{start,poll,stop}`
  used by the live train map modal to fetch the GPS position of a
  specific train on demand (only while the modal is open).

## Use cases

- **Multiple variants of the same route** — give each one a name and
  its own filter. *Werk* (Hilversum → Duivendrecht, Mon–Fri 08:00 ±60
  min) and *Weekend* (same stations, no filter) sit side by side on
  the dashboard with their own headings.
- **Daily commute display** — pin one or two routes on a wall-mounted
  HA dashboard so you see the next trains plus their delays at a
  glance, without opening the NS app.
- **"Time to leave" automation** — trigger a TTS notification a few
  minutes before your usual train departs, scaling the warning by the
  current delay value (so you get extra heads-up when the train is
  late).
- **Live train map for kids** — pair the live-map icon with a tablet
  in the hallway so children can see the train approaching on a real
  rail map before you head out the door.
- **Travel-cost reporting** — combine the `Total travel time` and
  `total km` attributes with HA statistics to track how much time
  you actually spend on rails per week or per month.

## Known limitations

- **Live GPS is Dutch OBIS only.** Positions come from NS's own
  vehicle feed, with ProRail's public `NS_treinlocaties` feed behind
  it. Both carry trains reporting over OBIS in the Netherlands, so a
  DB ICE, NMBS or Eurostar on a foreign stretch is on neither; the
  live-map icon is hidden for those legs. The vehicle feed is national
  — one request covers every train — so it is fetched once per ten
  seconds and shared by every route and every open map, whatever is
  pinned.
- **Composition data has gaps.** Some trains do not appear in the
  `/v2/journey` endpoint (typically older NS rolling-stock or trains
  outside the active timetable window). The integration logs one
  warning the first time and falls back gracefully — the trip itself
  still renders without the carriage breakdown.
- **Trips list is not persisted by Recorder.** Per-trip details are
  exposed via `extra_state_attributes` for the Lovelace card, but
  the JSON blob exceeds Recorder's 16 384-byte limit and Recorder
  drops it. State history (`sensor.ns_*` itself) is recorded
  normally; only the rich attribute history is dropped.
- **NS API quota.** The free `Ns-App` subscription limits requests
  per minute. Default poll cadence (5 min) is well within the limit
  for a reasonable number of routes; very aggressive intervals
  combined with many routes plus `fetch_composition: true` can hit
  the cap.

## Troubleshooting

- **"Configuration error" on the card after a Home Assistant
  update** — usually means the Lovelace resource path was lost. Try
  *Settings → Devices & services → NS Reisadvies → ⋮ → Reload*. If
  that doesn't help, manually re-register the resource:
  *Settings → Dashboards → Resources → Add resource*, URL
  `/ns_reisadvies/ns-reisadvies-card.js?v=2.11.0`, type "JavaScript
  Module".
- **Sensor goes unavailable repeatedly** — check
  *Settings → System → Logs* for `ns_reisadvies` warnings. The
  coordinator logs the first failure and the recovery only (Silver
  rule), so a long sequence of `unavailable` log lines means NS is
  actually returning errors. Verify your API key on
  <https://apiportal.ns.nl/> and try the reauth flow if the key was
  rotated.
- **Reauth dialog appears unexpectedly** — Home Assistant opens it
  whenever NS returns HTTP 401/403. Paste a fresh key from
  apiportal.ns.nl into the dialog; it is verified with a real probe
  before being saved.
- **Live-map icon is missing on some legs** — the operator runs on a
  network that's not in ProRail's OBIS feed (DB ICE, NMBS, Eurostar).
  Expected behaviour, not a bug.
- **Train composition images do not load** — the most likely cause
  is that the NS API key does not have the `Reisinformatie API
  v2/v3` subscription beyond the standard `Ns-App` tier. Either
  enable the relevant subscription on `apiportal.ns.nl` or turn off
  *Fetch train composition* in the integration options.

For everything else, attach the integration's *Diagnostics* dump to
your bug report (*Settings → Devices & services → NS Reisadvies →
⋮ → Download diagnostics*). The dump redacts the API key and the
opaque `ctxRecon` identifiers.

## Examples

A "leaving in 5 minutes" notification driven by the next departure:

```yaml
automation:
  - alias: "Warn me 5 min before my morning train"
    trigger:
      - platform: template
        value_template: >-
          {% set next = state_attr('sensor.ns_hilversum_duivendrecht', 'trips')[0] %}
          {% set planned = next.legs[0].origin.plannedDateTime %}
          {{ as_timestamp(planned) - as_timestamp(now()) | int < 300 }}
    condition:
      - condition: time
        weekday: [mon, tue, wed, thu, fri]
        after: '06:30:00'
        before: '09:30:00'
    action:
      - service: notify.mobile_app_phone
        data:
          title: "Train leaves in 5 min"
          message: >-
            {% set t = state_attr('sensor.ns_hilversum_duivendrecht', 'trips')[0] %}
            Platform {{ t.legs[0].origin.actualTrack or t.legs[0].origin.plannedTrack }},
            delay {{ t.legs[0].origin.actualDateTime != t.legs[0].origin.plannedDateTime }}
```

A notification when the next train is delayed or cancelled on a
weekday morning, using the delay sensor:

```yaml
automation:
  - alias: "My train is delayed"
    triggers:
      - trigger: state
        entity_id: sensor.ns_hilversum_duivendrecht_delay
        attribute: status
        to: [delayed, cancelled]
      - trigger: state                 # a new train moved to the front
        entity_id: sensor.ns_hilversum_duivendrecht_delay
        attribute: train
      - trigger: time                  # already delayed before the window
        at: "07:30:00"
    conditions:
      - condition: time
        weekday: [mon, tue, wed, thu, fri]
        after: "07:30:00"
        before: "09:30:00"
      - condition: template
        value_template: >-
          {{ state_attr('sensor.ns_hilversum_duivendrecht_delay', 'status')
             in ['delayed', 'cancelled'] }}
    actions:
      - action: notify.mobile_app_phone
        data:
          title: >-
            {{ state_attr('sensor.ns_hilversum_duivendrecht_delay', 'train') }}
            {{ state_attr('sensor.ns_hilversum_duivendrecht_delay', 'status') }}
          message: >-
            {{ state_attr('sensor.ns_hilversum_duivendrecht_delay', 'planned') }}
            now {{ state_attr('sensor.ns_hilversum_duivendrecht_delay', 'expected') }},
            platform {{ state_attr('sensor.ns_hilversum_duivendrecht_delay', 'track') }}
```

Pin a trip from a script (the same call the heart icon makes):

```yaml
script:
  pin_my_morning_trip:
    sequence:
      - service: ns_reisadvies.track_trip
        target:
          entity_id: sensor.ns_hilversum_duivendrecht
        data:
          ctx_recon: "VXJpY2..."
```

## How data is updated

- A `DataUpdateCoordinator` per route polls the NS travel-advice API
  every `scan_interval_minuten` minutes (default 5, range 1 – 60).
  Each coordinator fetches `/v3/trips`, then per-pinned-favourite
  `/v3/trips/trip` calls in parallel, optionally followed by
  `/v2/journey` for carriage composition.
- The stations geo cache (`/v2/stations`) is fetched at most once per
  Home Assistant boot, on demand from the live train map.
- The full NL rail network (`ProRail Spoorbaanhartlijn`) is cached
  weekly to disk under `custom_components/ns_reisadvies/www/rail.geojson`
  and served via the integration's static path so the Lovelace card
  can render it as a base layer without re-downloading.
- Live train GPS is polled only while the live-map modal is open, at
  `live_map_refresh_seconds` cadence (default 10 s, range 5 – 60).
- On transient NS API failures the coordinator logs **once** when it
  flips to unavailable and **once** when it recovers. Sensors flip to
  `unavailable` while the coordinator is failing, then flip back.

## Quality

This integration declares
[`quality_scale: platinum`](https://developers.home-assistant.io/docs/core/integration-quality-scale)
in the manifest. The actual rule-by-rule status lives in
[`quality_scale.yaml`](custom_components/ns_reisadvies/quality_scale.yaml)
in the integration root and is kept honest as work progresses
(`done` / `todo` / `exempt` with reasons).

## Data sources

| Endpoint                                                            | Used for                                              |
|---------------------------------------------------------------------|-------------------------------------------------------|
| `gateway.apiportal.ns.nl/reisinformatie-api/api/v3/trips`           | Trip planning per route.                              |
| `gateway.apiportal.ns.nl/reisinformatie-api/api/v3/trips/trip`      | Per-trip detail for pinned favourites.                |
| `gateway.apiportal.ns.nl/reisinformatie-api/api/v2/journey`         | Train composition (opt-in).                           |
| `gateway.apiportal.ns.nl/reisinformatie-api/api/v2/stations`        | Station coordinates for the live map.                 |
| `utility.arcgis.com/.../NS_treinlocaties/FeatureServer/0/query`     | Live train GPS positions (ProRail OBIS).              |
| `maps.prorail.nl/.../ProRail_basiskaart/FeatureServer/6/query`      | Full NL rail network (weekly cache).                  |

## Development

- Issues / feature requests:
  <https://github.com/Meppies/ha-ns-reisadvies/issues>
- Brand assets (`icon.png` + `icon@2x.png`) ship with the integration in
  `custom_components/ns_reisadvies/brand/`, where Home Assistant and the
  Marketplace read them for a custom integration. They are not in
  [home-assistant/brands](https://github.com/home-assistant/brands).
- Tests run with `pytest tests/` from the repo root (requires
  `homeassistant`, `pytest`, `pytest-asyncio`, `pytest-homeassistant-custom-component`).

## Licence

MIT — see [LICENSE](LICENSE).
