# AlterMater TF‑X1 User Guide

**Set up your display, make it your own, and build on it from a computer.**

This guide covers the TF‑X1 and the AlterMater Customer Portal. Controls may vary with the capabilities reported by your display’s firmware.

## 1. Before you start

- Your TF‑X1, a USB‑C cable, and a reliable USB power supply.
- An internet-connected **2.4 GHz Wi‑Fi network**, a phone or computer, and an email address you can access.
- The **pairing code** shown below the hotspot password on the display's Wi-Fi setup screen. A factory-enrolled display can show this code before it joins Wi-Fi. Connect the display to Wi-Fi before pairing it in the Customer Portal. Codes supplied with older displays still work.

| What you want to do | Where to go |
| --- | --- |
| Create an account, sign in, and manage your display | [Customer Portal](https://altermater.spotairpod.com/) |
| Set up Wi‑Fi while connected to the display’s hotspot | [Local Wi‑Fi setup](http://192.168.4.1/) |
| Manage registered devices or request an update as an administrator | [Merchant Console](https://altermater.spotairpod.com/admin/) |
| Diagnose and configure displays as an administrator | [Developer Console](https://altermater.spotairpod.com/dev/) |

## 2. Connect your display to Wi‑Fi

1. **Plug the display into USB‑C power.** Wait for **Wi‑Fi setup**. The display reconnects automatically if it already has a working Wi‑Fi connection. To change networks or redo setup, hold the touch area for about three seconds.
2. **Join the display’s hotspot.** On your phone, open Wi‑Fi settings, select the TF‑X1 network shown on the display, and enter the password shown there. Keep the connection if your phone says it has no internet access.
3. **Open the setup page.** If it doesn’t open automatically, visit [192.168.4.1](http://192.168.4.1/) while still connected to the hotspot. You can also follow these steps on a computer.
4. **Choose your home network.** Select your **2.4 GHz Wi‑Fi** and enter its password. If the network doesn’t appear, enter its name manually. Use the button to test and save the connection, then wait for the display to restart. The setup page’s language and button text may vary by firmware.
5. **Return your phone or computer to its usual network.** Once setup is complete, leave the display connected to USB‑C power. It will try to reconnect to the saved Wi‑Fi whenever it starts.

| Password or code | Where to enter it |
| --- | --- |
| Eight-digit hotspot password shown on the display | In your phone or computer’s Wi‑Fi settings when joining the TF‑X1 hotspot |
| Home Wi‑Fi password | On the display’s local setup page |
| Six-digit email verification code | On the sign-up or password reset page |
| Pairing code on the display's Wi-Fi setup screen | On the **Pair your display** screen in the Customer Portal. An already paired display stays in the same account after Wi-Fi setup. |

## 3. Create an account and pair your display

1. Open the [Customer Portal](https://altermater.spotairpod.com/) on your phone or computer and select **Create Account**. Enter your email address and select **Send code**. The code expires after 10 minutes. Check spam if it doesn’t arrive, or resend once the countdown ends.
2. Enter the email code and choose a password of at least eight characters. Select **Create Account**. On another phone or computer, choose **Sign In** and use the same account.
3. On **Pair your display**, enter the device pairing code. You can name the display, for example **Desk Display**. Select **Pair Device**.
4. In **Device Overview**, look for **Online**, the current firmware version, and the screen preview. Use a quick page button and confirm that the display on your desk changes pages. You’ve now verified power, Wi‑Fi, pairing, and control.
5. Under **This Device → Placement**, add a note such as **Home office desk**. Select the note to edit it, or save it blank to clear it. Choose **Pair Another Device** to add a second display. Use the selector at the top to switch between your displays.

On a phone, use **Menu**. On a computer, use the navigation on the left. If you see **Offline** on your first visit, complete Wi‑Fi setup and wait for the display to reconnect. Once it is paired and online, you can manage it over the internet from another location.

## 4. Customize your everyday display

| What you want to do | How to do it |
| --- | --- |
| Choose the pages you see | Open **Display & Clock Faces**, choose your pages, and use the move controls to order them. Select **Save Display Pages**. Keep at least one page. The first page is your home page. |
| Change the face and brightness | Pick a style under **Clock Faces**. Use **Brightness** and **Night Dimming** to set how bright the display is. |
| Set language, time, and weather | Open **Preferences** and set **Display language** and **Time format**. Enter a city under **Time zone and city** and select **Apply**. Alarms follow the display’s local time. |
| Manage to-dos | Add, check off, or remove items under **Content → To-dos**. The display’s to-do page shows up to four items. |
| Set alarms and countdowns | Under **Content → Alarms**, set a time, repeat days, and a name. Under **Timer**, choose a duration. Pause, resume, or reset it as needed. |
| See your next reminder at a glance | Add the calendar page or choose the Modular clock face. To show your custom reminder titles, turn off the setting that hides names under **Alarms**. |
| See market data or assistant status | Add **Markets** or **Status** to your pages. They reflect data sent by the server. Administrators can manage the watchlist or test assistant status in the Developer Console. |
| Manage your account or get help | Open **Profile**, check sessions or change your password under **Security & Sign-in**, or send a support request under **Feedback & Tickets**. |

For a bedside display, try Clock and Weather with **Night Dimming**. For a work desk, try the Modular clock face, Calendar, and Timer.

| On the display | What it does |
| --- | --- |
| Tap once | Switch to the next page you enabled. Tap to dismiss an alarm or timer notification. |
| Double-tap quickly | Switch clock faces. |
| Hold for about one second and release on the Timer page | Start, pause, or resume a 25-minute focus session. |
| Hold for about three seconds | Open Wi‑Fi setup. |

On firmware with offline reminders, synced alarms and timers can still alert you while the display has power and a valid clock. After a complete power loss, reconnect to set the time. Changes made in the portal while the display is offline sync when it reconnects.

## 5. Set up sound and U.S. weather alerts

1. Under **Chimes & Alerts → Display audio mode**, choose **English speech** or **Chimes and tones**. Set **Volume** and select **Preview** to hear it on your display. The **Hourly chime** switch controls announcements on the hour.
2. Set daily quiet hours under **Do Not Disturb**, or select **Mute for 1 Hour**. You can allow sound for severe and extreme weather alerts. Manually triggered previews can still play.
3. In **U.S. Weather Alerts**, select **Use the device city**, or **Choose a U.S. region manually** to monitor an entire state or territory or a specific county. Select **Save Region**, then **Refresh Alerts**. The alert region can differ from the city used for weather and local time.
4. When an alert is active and your display is online with speech support, select **Preview English Alert on Display**. The audio begins with “Alert preview” and the display shows **PREVIEW**. During an actual spoken alert, compatible firmware shows the event, severity, affected area, and expiration time before returning to your previous page.

Alert data comes from the U.S. National Weather Service. In an emergency, also follow official alerts for your area.

## 6. Update firmware remotely

1. Sign in from a phone or computer. Select the display you intend to update and check that it is **Online**.
2. Open **Device Overview → Firmware Update** and select **Check for updates**. Compare **Current version** with **Available version**.
3. When an eligible version appears, select **Update firmware**. Confirm the target device and version. Keep the display connected to USB‑C power and Wi‑Fi. You can close the browser and return later to check the same display from another location.
4. Wait for the display to restart. Once you see **Update complete**, check the current version and online status. Depending on the firmware, the portal may show a waiting status, device confirmation, or a progress percentage.
5. If you see **Update failed**, read the reason on the page. If the display reconnects on its previous version, select **Retry update** when available. If it stays offline or the screen remains blank, contact support with the previous version and any error shown.

Publishing firmware and sending an update to one display are separate actions. You can update a display paired to your account. An administrator can also open **Merchant Console → Devices → Firmware Update** for the selected display and start the update remotely.

**Automatic recovery** requires rollback-capable firmware from 0.4.6 onward, a compatible bootloader, and two application partitions. On a device configured this way, the bootloader returns to the previous bootable version if the new one fails its first-boot check. The screen may go dark briefly during a restart. The production OTA catalog listed **0.4.4 on December 9, 2026**. Check the version and capabilities of your own unit.

## 7. Make it your own on a computer

### Start with the web controls

Build a layout with your chosen pages, clock face, brightness, city, alert region, and reminders. Administrators can use the Developer Console to switch pages, test the screen, inspect the connection, simulate assistant status, and manage the market watchlist. A phone or computer browser is enough for these changes.

### Source code and permission

The [AlterMater GitHub repository](https://github.com/korllo/AlterMater) can be viewed publicly. Its README currently identifies the project as proprietary. Obtain permission from the project owner before copying, modifying, redistributing, or publishing firmware based on that source. The public repository, hosted service, and authorized source package may be on different revisions. Match your device to the appropriate code before developing against it.

### Run a local demo

After obtaining the matching source, install Python 3 on your computer. From the repository root, run the following command.

~~~sh
python backend/server.py --host 127.0.0.1 --port 8080 --no-geo --demo
~~~

Open the [local Customer Portal](http://127.0.0.1:8080/) or [local Developer Console](http://127.0.0.1:8080/dev/). The demo uses sample data, listens only on the computer, and does not require sign-in.

### Connect a real test display

1. Start a separate local service with its own data directory on a trusted network. In the preceding command, set the host to **0.0.0.0**, remove **--demo**, and make the port reachable on that local network.
2. On the computer running the service, open the [local Merchant Console](http://127.0.0.1:8080/admin/) and follow the prompts to create the first administrator. Sign in as that administrator to open **/dev/**.
3. Join the same network on the test display and point its backend URL at your computer as described below. Ask the project owner for enrollment information for your test unit, or enroll a new test unit using the instructions included with the source. The repository provides **deploy/provision_device.py**. When the display appears online, switch a page or run a screen test to confirm it is connected.

### Inspect the display over USB

Connect your test unit with a data-capable USB‑C cable. Open the correct serial port at **115200 baud** and send commands with a newline. Close other programs using that serial port first.

| Command | What to look for |
| --- | --- |
| **PING** | **PONG:TFX1** confirms the serial connection. |
| **STATUS** | Current page, clock face, IP address, and backend URL. |
| **NET:STATUS** | Network status. |
| **PAGE:clock** | Temporarily switch to the clock page if it is enabled. The next server sync can change the page again. |
| **OTA:STATUS** | Application partition and boot confirmation state on firmware with first-boot checks. |

For a test unit you are authorized to maintain, you can use **CFG:BACKEND=http://PC-LAN-IP:8080/api/v1**. Replace **PC-LAN-IP** with your computer’s address on the local network. This command saves the backend URL and restarts the display. Run **STATUS** first to record the previous URL. Restore it with the same command. Remove Wi‑Fi passwords, pairing codes, device keys, and session credentials before sharing logs.

### Make a change, build it, and test it

| What you want to change | Source file |
| --- | --- |
| Clock face colors, numerals, tick marks, and hands | **firmware/tfx1/clock_faces.h** |
| Weather, calendar, to-dos, timer, markets, and assistant layouts | **firmware/tfx1/desktop_pages.h** |
| Full-screen weather alert and animation | **firmware/tfx1/weather_card.h** |
| Touch behavior, provisioning, and networking | **firmware/tfx1/tfx1.ino**, **firmware/tfx1/net.h** |
| Browser rendering of the display | **backend/web/assets/preview.js** |

For a source revision that contains these files, set up **ESP32 Arduino Core 2.0.12**, **TFT_eSPI 2.5.43**, and **ArduinoJson 6.17.2**. Use **firmware/User_Setup.h** in a board-specific copy of TFT_eSPI. Start by changing one color, then compile from the repository root.

~~~sh
arduino-cli compile --fqbn "esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc" --build-path firmware/build firmware/tfx1
~~~

Use a spare display for the first test. Before writing firmware, back up its original image and settings, confirm the hardware, partition table, and bootloader, and use the project owner’s flashing and recovery instructions for your board. A full flash image can overwrite Wi‑Fi settings and device credentials. For custom OTA, use a separate release environment and test downloading, the first-boot check, and recovery.

Check the startup screen, touch navigation, Wi‑Fi reconnection, time and alarms, audio, and restart after a power cycle. See **tools/screen_preview/README.md** for native-resolution previews, **docs/build.md** for build details, **docs/protocol-v2.md** for the device protocol, and **docs/ota-rollback.md** for recovery.

## 8. Troubleshooting

| Issue | What to check |
| --- | --- |
| Your phone rejects the hotspot password | Confirm you selected the hotspot shown on the display. Forget the saved network, reconnect, and use the password currently shown on the display. |
| The Wi‑Fi setup page won’t open | Stay on the TF‑X1 hotspot and open [192.168.4.1](http://192.168.4.1/). Return to your regular network after setup. |
| The display has power but is offline | Check the home network’s internet connection and use 2.4 GHz Wi‑Fi. If you moved the device or changed routers, hold the touch area for about three seconds to set up Wi‑Fi again. |
| The email code hasn’t arrived, or the pairing code is invalid | Check spam and wait for the resend timer. If the pairing code was used, ask the seller to check the MAC address on the device label. |
| The clock, weather, or alert region is wrong | Check the configured city in **Preferences** and the monitored region separately in **U.S. Weather Alerts**. |
| There’s no sound, or alert preview is unavailable | Check the device is online and the volume is above zero. Try **Preview** first. An alert preview requires an active alert and speech support. |
| The screen is very dim or stays blank after an update | Check power. If the device is online, try **Run Screen Test**. During an update, keep it powered and allow it to restart and report its status. |

When you open a ticket under **Feedback & Tickets**, include the display name, the last four characters of its MAC address, its firmware version, the steps you took, and a screenshot of any error. If the seller needs the full MAC address to verify the unit, send it through their official support channel.
