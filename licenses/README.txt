OPEN-SOURCE SOFTWARE IN LAUNDRY POS

Laundry POS itself is not open source. It uses the open-source software below, which stays under its own licences.


Qt 6.10.2 and Qt for Python (PySide6 and Shiboken6) 6.10.2
----------------------------------------------------------
Copyright (C) The Qt Company Ltd. and other contributors.

These libraries are used under the GNU Lesser General Public License, version 3 (LGPL-3.0.txt), which adds to the GNU
General Public License, version 3 (GPL-3.0.txt). They are unmodified.

Source code:
  Qt               https://download.qt.io/official_releases/qt/6.10/6.10.2/single/
  Qt for Python    https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.2-src/

Qt also contains software by others, listed with its licences at:
  https://doc.qt.io/qt-6/licenses-used-in-qt.html

Your right to change these libraries: they are separate files, in the folders PySide6 and shiboken6 inside the installed
app and the libpyside6 and libshiboken6 files beside them (Windows: _internal. Mac: Laundry POS.app/Contents/Frameworks).
You may replace them with your own compatible build.
On a Mac, sign the app again afterwards: codesign --force --deep --sign - "Laundry POS.app"
You may reverse engineer Laundry POS as far as needed to find faults in such changes.


Everything else
---------------
The installed app has one more file here for each other library it contains (for example matplotlib.txt, numpy.txt and
Python.txt), with its copyright notice and licence.
