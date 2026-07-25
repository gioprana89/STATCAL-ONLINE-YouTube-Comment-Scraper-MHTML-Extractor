STATCAL ONLINE - YouTube Comment Scraper & MHTML Extractor
==========================================================

RECOMMENDED APPLICATION NAME
----------------------------
STATCAL ONLINE - YouTube Comment Scraper & MHTML Extractor

FILES
-----
1. main.py                         Streamlit user interface and Excel/CSV export.
2. youtube_extractor.py            MHTML and live-result normalization engine.
3. requirements.txt                Required Python packages.
4. logo_statcal.png                STATCAL logo.
5. app_icon.ico                    Windows shortcut icon.
6. Install and Run.bat             First-time installation and launch.
7. Run App.bat                     Launch after installation.
8. Create Desktop Shortcut.bat     Creates a Windows desktop shortcut.
9. .streamlit/config.toml          Streamlit upload configuration.

FIRST RUN ON WINDOWS
--------------------
1. Install Python 3.10 or newer and enable Add Python to PATH.
2. Extract this package into a permanent folder.
3. Double-click Install and Run.bat.
4. The application should open in the default browser.

SUBSEQUENT RUNS
---------------
Double-click Run App.bat.

MHTML WORKFLOW
--------------
1. Open a YouTube video in Chrome or Edge.
2. Scroll until the required comments are loaded.
3. Open replies that must be included.
4. Press Ctrl+S.
5. Select Webpage, Single File and save as .mhtml.
6. Upload the archive in the application.

IMPORTANT
---------
An MHTML archive contains only page elements that were loaded when the file was saved.
The number of extracted comments can therefore be much smaller than YouTube's displayed
comment total. Live URL extraction is best-effort because it depends on an unofficial
third-party downloader and YouTube's changing internal response structure.
