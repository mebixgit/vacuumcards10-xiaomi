# Xiaomi Robot Vacuum S10+ for Home Assistant

Community (HACS) integration for the **Xiaomi Robot Vacuum S10+** (hardware B105, Mi Home model
`dreame.vacuum.r2211o`). It includes a **management card with the live cleaning map**, shown on its own **Vacuum** page in the sidebar.

- **Sign in with Google** on Xiaomi's own sign-in page. You can do it on this computer or by scanning a
  QR code with your phone. Your Google password never reaches Home Assistant.
- Vacuum entity: start, pause, stop, return to dock, locate, suction level.
- The map is drawn as an `image` entity. It shows rooms in colour, walls, the robot path, the robot,
  the dock, no-go zones, no-mop zones and virtual walls.
- Clean by room or by zone, with 1 to 3 passes.
- Sensors for battery, state, errors, cleaning time and area, and brush and filter wear. Selects for
  suction, water and cleaning mode. Buttons to reset consumables and to refresh the map.
- The bundled Lovelace card `custom:xiaomi-vacuum-map-card` loads automatically. You don't need to add
  a resource.

## Install

1. In HACS, open **⋮ → Custom repositories** and add this repository as type **Integration**.
2. Install **Xiaomi Robot Vacuum S10+**, then restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Xiaomi Robot Vacuum S10+**.

To install by hand, copy `custom_components/xiaomi_s10_vacuum` into your `config/custom_components/`.

## Signing in with a Google account

1. Pick the server region your Mi Home app uses. Europe is `de`.
2. Choose **Sign in with Google on Xiaomi's page**.
3. Xiaomi's sign-in page opens in a new window. If the browser blocks it, press **Open website**.
   Choose **Sign in with Google** and finish signing in.
4. The setup dialog continues by itself. Pick your vacuum.

**On a phone instead:** choose **Scan a QR code with your phone**. Scan the code with the phone's camera
or any QR scanner, sign in with Google on the page that opens, then press **Submit**. The Mi Home app's
scanner is for adding devices, so don't use it for this.

The sign-in link and the code are valid for 5 minutes. Your Google password never reaches Home
Assistant. The integration stores the Xiaomi `passToken` and uses it to renew the session. If Xiaomi
revokes it, Home Assistant shows a **Re-authenticate** prompt.

There's also an advanced fallback: **paste a session text**.

## The card

**Quickest way:** once the robot is set up, a **Vacuum** page appears in the Home Assistant sidebar
(robot icon). It shows the map card for every S10+, with nothing to configure. If you don't see it,
refresh the browser or the Companion app once.

To put the card on one of your own dashboards instead: edit the dashboard, choose **Add card**, search for
**Xiaomi S10+ vacuum map**, or paste this into a **Manual** card:

```yaml
type: custom:xiaomi-vacuum-map-card
entity: vacuum.xiaomi_robot_vacuum_s10
# map_entity: image.xiaomi_robot_vacuum_s10_map   # found automatically
# title: Downstairs
# appearance: auto        # auto (follows HA dark mode) | light | dark
```

The card uses an iOS look: the system font and colours, segmented controls, grouped lists, a frosted map
button, and round control buttons. It switches to the iOS dark palette when Home Assistant is in dark mode.

- **Full clean** starts a normal cleaning run.
- **Rooms**: tap rooms on the map or in the list, choose the number of passes, then press **Clean N rooms**.
- **Zone**: drag on the map to draw up to 4 rectangles, then press **Clean N zones**. Tap a zone to remove it.
- The card also has suction, water and mode chips, the pause, stop, dock, locate and refresh-map buttons,
  and consumable bars.

The map entity also exposes `calibration_points` and `rooms`. Other map cards, such as
`lovelace-xiaomi-vacuum-map-card`, can use it as a camera or image source.

## Services

| Service | Data |
| --- | --- |
| `xiaomi_s10_vacuum.clean_rooms` | `rooms: [1, 3]`, `repeats`, `suction` (0 to 3), `water` (1 to 3) |
| `xiaomi_s10_vacuum.clean_zone` | `zones: [[x1, y1, x2, y2]]` in robot millimetres, `repeats`, `suction`, `water` |
| `xiaomi_s10_vacuum.refresh_map` | — |

Room ids and names are in the `rooms` attribute of the vacuum entity and of the map entity.

## How it works / limitations

- This is a cloud integration (`cloud_polling`). It polls the robot's MIoT properties every 10 s. It
  refreshes the map every 15 s while the robot cleans and every 5 min when idle.
- The S10+ is made by Dreame. The integration uses the Dreame MIoT layout: state 2.1, battery 3.1,
  suction 4.4, start-custom action 4.1, request-map action 6.1. Map files come from the Xiaomi cloud
  (`/v2/home/get_interim_file_url`) and are decoded locally.
- **Not yet tested against a real S10+ or a live Xiaomi account.** The protocol details come from public
  research on Dreame-built robots. Some parts still need confirming on real hardware: the room and zone
  cleaning payload, encrypted map files, and the session-link step. If something fails, open an issue
  with a debug log. To get one, add this to `configuration.yaml`:
  ```yaml
  logger:
    logs:
      custom_components.xiaomi_s10_vacuum: debug
  ```
- Some firmware versions encrypt map files. If the log says *"map file is encrypted"*, enter the model's
  AES IV under **Configure** on the integration.
- This project is not affiliated with Xiaomi or Dreame.

## Development

`tests/test_config_flow.py` runs the setup dialog inside a real Home Assistant, with the Xiaomi cloud
mocked. It needs `pytest-homeassistant-custom-component`; run it with `pytest tests`.

`tests/test_offline.py` tests the map decoder and the Xiaomi cloud signing and sign-in. It uses
synthetic data and a fake local server. It needs `Pillow`, `cryptography` and `aiohttp`, but not Home
Assistant.

```
python tests/test_offline.py
```

`tests/card_preview.html` renders the card against a mock Home Assistant (add `?panel=1` for the Vacuum page). Serve the repository root,
for example with `python -m http.server`, then open `/tests/card_preview.html`. Run the tests first,
because they generate the sample map the preview uses.
