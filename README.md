# iPhone location toggle

A one-tap Home Screen button that sets a simulated GPS location on your own iPhone, and removes it on the second tap. No cable and no jailbreak.

An always-on computer holds the simulated-location session on the phone through [pymobiledevice3](https://github.com/doronz88/pymobiledevice3). The phone and the computer talk through a private [Tailscale](https://tailscale.com) network. An iOS Shortcut calls the computer.

Use this only on a phone that you own. While it is on, all apps on the phone see the simulated location, including Find My and Maps.

## What you need

- An iPhone with Developer Mode on.
- A computer that is always on (the "server"). This was built on Windows Server 2022.
- A second computer with a USB cable for the one-time pairing. On Windows, this computer also needs the Apple Devices app.
- Python 3 and pymobiledevice3 on the two computers: `pip install pymobiledevice3`
- Tailscale on the phone and on the server, signed in to the same account.

## Setup

### 1. Phone

1. Install Tailscale and sign in.
2. Set Developer Mode to on: Settings > Privacy & Security > Developer Mode, then restart and confirm with the passcode.
   If the switch is not shown, connect the phone to the computer with the cable and run `python -m pymobiledevice3 amfi reveal-developer-mode`.

### 2. Pairing (one time, with the cable)

1. Connect the phone to the second computer with the cable and accept "Trust This Computer".
2. Make sure that a location command works through the cable:
   `python -m pymobiledevice3 developer dvt simulate-location set -- <lat> <lon>`
3. Copy the pairing record to the server. It is the file `remote_<identifier>.plist` in the `.pymobiledevice3` folder of your home folder. Put it in the same folder on the server. This file contains a private key, so keep it private.
4. Give the server the host ID of this computer. The phone knows the pairing by a host ID that pymobiledevice3 calculates from the computer name, so a different computer is refused. To get the ID, run this on the computer that made the pairing:
   `python -c "from pymobiledevice3.pair_records import generate_host_id; print(generate_host_id())"`
   Then add the ID to the copy of the record on the server as the key `host_identifier`:
   `python -c "import plistlib,sys; p=sys.argv[1]; d=plistlib.load(open(p,'rb')); d['host_identifier']=sys.argv[2]; plistlib.dump(d,open(p,'wb'))" <path to the plist> <host ID>`

### 3. Server

1. Install Tailscale and sign in to the same account.
2. Copy `server-setup/spoof_service.py` to a folder on the server.
3. Copy `server-setup/config.example.json` to `config.json` in the same folder and fill it in:

   | Key | Meaning |
   |---|---|
   | `phone_ip` | Tailscale address of the phone |
   | `lat`, `lon` | The location to simulate |
   | `label` | Text shown in the reply, for example the place name |
   | `token` | A long random string. This is the secret key in the URL |
   | `port` | Port of the service (default 8765) |
   | `home` | Home folder that contains the pairing data from step 2 |

4. Start it: `python spoof_service.py`
5. To start it at each boot on Windows, make a scheduled task. Example:
   `schtasks /create /tn SpoofService /sc onstart /ru SYSTEM /tr "C:\path\to\python.exe C:\path\to\spoof_service.py"`
   Use the full path of `python.exe`. pymobiledevice3 must be installed for all users (`pip install` in an administrator prompt), or the SYSTEM account cannot find it.

Keep `config.json` private. Let only your own Tailscale devices reach the port.

### 4. Shortcut on the phone

1. In the Shortcuts app, make a new shortcut.
2. Add "Get Contents of URL" with `http://<server Tailscale address>:8765/toggle?key=<token>`
3. Add "Show Notification" with the result of step 2.
4. Add the shortcut to the Home Screen.

## URLs

All URLs need `?key=<token>`.

| URL | Result |
|---|---|
| `/toggle` | Changes the state |
| `/on` | Sets the simulated location |
| `/off` | Goes back to the real location |
| `/status` | Shows the state |

## Limits

- To set it to on, the phone must be on Wi-Fi, unlocked, and connected to Tailscale. On mobile data, the phone refuses new developer connections.
- A simulated location that is already on stays on when the phone goes from Wi-Fi to mobile data.
- Off works on mobile data too. The server stops the session and the phone shows its real location again.
- Tailscale must stay connected while the simulated location is on.
- After a restart of the phone, unlock it one time before you use the button.
- Simulated GPS does not change your IP address, and it does not make Bluetooth or local Wi-Fi devices reachable.
- Tested with one iPhone 15 on iOS 27.2 and pymobiledevice3 11.83.2.

## Licence

MIT. See [LICENSE](LICENSE).
