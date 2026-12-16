@echo off
rem Starts the news radar (Streamlit app + 5-minute poller) in a minimized window.
rem A copy of this file sits in the Windows Startup folder, so it runs at every login. Delete that copy to stop auto-start.
rem Open http://localhost:8501 on this PC, or http://<this PC's Wi-Fi address>:8501 on your phone.
cd /d "C:\Users\Vatsu\Desktop\project\news-radar"
start "News Radar" /min "C:\Users\Vatsu\AppData\Local\Programs\Python\Python314\python.exe" -m streamlit run app.py --server.headless true --browser.gatherUsageStats false
