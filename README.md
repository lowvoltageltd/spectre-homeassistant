# Spectre GPS for Home Assistant

See your Spectre GPS vehicles, machinery and boats in Home Assistant: on the map, in zones, and in automations.

This integration only reads. It cannot change anything in your Spectre account or control a vehicle.

## What you get

Each asset becomes a device with a location. It also gets an entity for each reading it has sent, so a trailer is not given a fuel gauge.

| Entity | Notes |
| --- | --- |
| Location | A `device_tracker`, so it appears on the map and works with zones |
| Ignition | |
| Speed | Unknown if the tracker went quiet while moving |
| Odometer | |
| Fuel level | If the vehicle reports it |
| Supply voltage | The vehicle's battery or charging voltage. It can become unknown if the power is cut completely, so an alert should cover that too |
| Driver | Needs a key with **Drivers** ticked. Whoever has checked in as driving, otherwise the vehicle's default driver, even while it is parked |
| WoF expiry, Registration expiry | If set in Spectre |
| Next service, Next service odometer | If set in Spectre |
| RUC remaining | If the vehicle has a RUC licence set |
| Last GPS fix | When the position was recorded |
| RUC meter, RUC licence end, Speed limit, Heading, Tracker battery voltage, Tracker connection | Switched off until you enable them |

New readings appear by themselves, and so do new vehicles if you want them to. If a tracker is swapped, the vehicle keeps its entities and history.

Drivers' phones are not imported. A vehicle that is being tracked by a driver's phone still appears, as the vehicle.

## Before you start

- Home Assistant 2026.10 or newer.
- API access switched on. An organisation admin can switch on **Customer API** in the portal under **Settings, Modules**.
- An API key. An organisation admin can create one in the portal under [Settings, API Access](https://app.spectre-gps.co.nz/settings/api). Tick only **Assets**. Add **Drivers** if you want to see each vehicle's driver.

A key sees the vehicles that the person who created it can see.

## Install

### Home Assistant 2026.11 or newer

The Marketplace is built in. It replaces HACS.

1. Go to **Settings, Marketplace** and choose **Add from link** at the top right. Connect a GitHub account if it asks you to.
2. Enter `https://github.com/lowvoltageltd/spectre-homeassistant` and choose **Add**.
3. Open **Spectre GPS** in the list and install it. Setup opens by itself. If Home Assistant asks for a restart first, restart it and follow **Set up** below.

### Home Assistant 2026.10, with HACS

1. In HACS, open the menu at the top right and choose **Custom repositories**.
2. Add `https://github.com/lowvoltageltd/spectre-homeassistant` with the type **Integration**.
3. Find **Spectre GPS**, download it, and restart Home Assistant.

### By hand

Copy `custom_components/spectre_gps` into the `custom_components` folder of your Home Assistant configuration, and restart.

## Set up

Go to **Settings, Devices & services, Add integration**, search for **Spectre GPS**, and paste the API key.

### Choosing vehicles

If your key can see more than one vehicle, setup asks whether you want all of them or only the ones you choose.

To change that later, go to **Settings, Devices & services, Spectre GPS** and select **Configure** (the gear). A vehicle you untick is removed from Home Assistant, along with its entities. Nothing changes in Spectre.

With **Add new vehicles automatically** on, a vehicle you add to Spectre later comes in by itself. If you choose your vehicles during setup, it starts switched off.

### How often it updates

Once a minute. One request covers all your vehicles. You can change it under **Configure** too. It can go down to 15 seconds for an automation that needs to react quickly.

This is on top of the tracker's own reporting. A parked vehicle only checks in now and then, so an old **Last GPS fix** on a parked vehicle is normal.

## Example: do something when a vehicle gets home

```yaml
automation:
  - alias: Ute is home
    triggers:
      - trigger: state
        entity_id: device_tracker.ute
        to: home
        not_from:
          - unavailable
          - unknown
    actions:
      - action: light.turn_on
        target:
          entity_id: light.driveway
```

Keep the `not_from` part. Without it, the automation also runs when Home Assistant restarts, or reconnects after an outage, while the vehicle is already home.

Think twice before letting a location unlock a door or open a gate. A position can be late or wrong.

## Good to know

- **Outages:** if Spectre cannot be reached, entities keep their last values for about 5 minutes before they become unavailable. With a longer update interval, they ride out one missed update.
- **Privacy:** Home Assistant keeps its own history of where each vehicle has been, and anyone who can log in to it can see that. To keep positions out of the history, exclude the `device_tracker` entities in the [recorder settings](https://www.home-assistant.io/integrations/recorder/).
- **Removing a vehicle:** one that is no longer in Spectre stays in Home Assistant as unavailable, so a tracker swap does not break your automations. Delete its device when you no longer need it. To remove one that is still in Spectre, untick it under **Configure**.
- **Your key:** revoke it in the portal at any time. Home Assistant then asks for a new one.

## Problems

[Open an issue](https://github.com/lowvoltageltd/spectre-homeassistant/issues) and attach the diagnostics file from the integration's menu. It leaves out your key, positions, names, plates and drivers. Never post your API key.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy && .venv/bin/pytest
```
