# StarBrailleDisplay driver for NVDA

An NVDA driver add-on for the integrated braille display of the Word-Star Braille Laptop, used by the China Braille Press.

Disclaimer: This driver add-on is implemented solely on the basis of a publicly available communication protocol. It is not official software from the device manufacturer, and it contains no proprietary code, firmware or other software components of the manufacturer. Users should be clearly aware that this add-on is in no way affiliated with the device manufacturer. Any legal liability and risk arising from the use of this add-on is borne entirely by the user.

## Features

- Displays NVDA output on the braille display.
- Detects routing cursor keys and other hardware buttons and reports them to NVDA.
- Repeats a held function key: the first repeat comes after half a second, then one every tenth of a second. Routing keys act once.
- Supports automatic detection and connection to the device by NVDA.
- Announces the device status when the device is started or woken up, such as waking up, ready, did not wake up, or disconnected.

## Installation

Download the latest add-on package from the GitHub Releases page and install it in NVDA.

Please make sure the driver for the corresponding device is installed and configured on your computer. It is recommended to get the latest driver version from the device manufacturer's official website.

## Button Layout

The Word-Star Braille Laptop is currently supported. Its button layout is described below.

### Word-Star Braille Laptop Button Layout

- Each braille cell has a corresponding routing cursor key above it. Pressing a routing key moves the edit cursor to the corresponding position.
- There are six buttons at the bottom of the device. The left and right sides each have a pair of two buttons, and there are two standalone buttons in the middle.
- From left to right, the buttons are:
  1. `previousLine` — default: previous line
  2. `previousScreen` — default: previous screen
  3. `buttonLeft` — default: Tab
  4. `buttonRight` — default: Enter
  5. `nextScreen` — default: next screen
  6. `nextLine` — default: next line

The `buttonLeft` and `buttonRight` gestures are intended as user-customizable keys. Their default actions can be changed in NVDA's Input Gestures dialog.

## Acknowledgements

Thanks to DeepSeek for its contributions to code writing, documentation and more.
