================================================================================
Project Title: Weka AI Voice Assistant
================================================================================

--------------------------------------------------------------------------------
Brief Description
--------------------------------------------------------------------------------
Weka AI Voice Assistant is a smart, interactive desktop voice assistant designed to simplify tasks and enhance productivity through conversational AI. It seamlessly listens to user commands via a microphone, processes them using either local AI models (via Ollama) or cloud-based AI (via Google Gemini), and responds verbally using Text-to-Speech. The assistant can perform a wide range of tasks including answering queries, controlling desktop applications, providing real-time weather and news updates, and managing alarms.

--------------------------------------------------------------------------------
Technology Stack and Tools Used
--------------------------------------------------------------------------------
* Programming Language: Python 3
* AI Integration:
  - Local Offline AI: Ollama (e.g., Llama 3)
  - Cloud AI: Google Gemini API
* Voice Recognition (STT): SpeechRecognition, OpenAI Whisper (for offline mode)
* Text-to-Speech (TTS): PowerShell (Windows native for high quality), pyttsx3
* Audio I/O: PyAudioWPatch (Windows), PyAudio (Linux/macOS)
* User Interface (GUI): CustomTkinter, Pillow (PIL)
* External APIs: 
  - OpenWeatherMap API (Weather)
  - NewsAPI (News headlines)
* Utilities & Tools: requests, wikipedia, pywhatkit, psutil, torch

--------------------------------------------------------------------------------
Features and Functionalities Implemented
--------------------------------------------------------------------------------
1. Dual AI Backends: Support for local offline execution using Ollama for privacy, or Google Gemini for cloud-powered responses.
2. Voice Activation: Continuous background listening with wake word detection ("Hey Weka", "Hey MJ").
3. Conversational AI: Natural language understanding and generation for dynamic conversations.
4. Offline Mode Support: Ability to run speech-to-text entirely offline using Whisper.
5. System Control: Open, close, and manage installed desktop applications and processes.
6. Information Retrieval: Fetch real-time weather information and the latest news headlines.
7. General Utilities: Search Wikipedia, set alarms, and send WhatsApp messages.
8. Interactive UI: A graphical user interface to visually display the assistant's state (Idle, Listening, Processing, Speaking).

--------------------------------------------------------------------------------
Installation/Execution Steps to Run the Project
--------------------------------------------------------------------------------
1. Prerequisites:
   - Python 3.9 or higher installed.
   - Microphone and speakers configured on your system.
   
2. Install Dependencies:
   Open a terminal in the project directory and run:
   > pip install -r requirements.txt

3. Environment Configuration:
   - Copy the `.env.example` file and rename it to `.env`.
   - Open `.env` and fill in your preferred configurations:
     * Add `GEMINI_API_KEY` if using the Gemini cloud backend.
     * Add `WEATHER_API_KEY` (OpenWeatherMap) and `NEWS_API_KEY` (NewsAPI) for those features.
     * Set `AI_BACKEND=ollama` (default) or `gemini`.

4. Offline AI Setup (If using Ollama):
   - Install Ollama (https://ollama.com).
   - Pull the default model by running in terminal:
     > ollama pull llama3

5. Run the Assistant:
   Start the application by running:
   > python main.py
   
6. Usage:
   - The GUI will launch, and Weka will announce when it is ready.
   - Say "Hey Weka" or "Hey MJ" to activate it.
   - Ask questions or give commands (e.g., "What is the weather?", "Open Calculator", "Stop listening").

--------------------------------------------------------------------------------
Team Members and Project Screenshots/Output
--------------------------------------------------------------------------------
Team Members:
- [Insert Team Member 1 Name Here]
- [Insert Team Member 2 Name Here]
- [Insert Team Member 3 Name Here]
(Note: Please update this section with the actual names of the developers/team members involved in this project.)

Project Screenshots/Output:
- [Insert Link/Path to Screenshot 1: Weka AI GUI Interface]
- [Insert Link/Path to Screenshot 2: Weka AI listening/processing state]
- [Insert Link/Path to Screenshot 3: Console Output Logs]
(Note: Please add your project screenshots in the /assets directory and update the links/paths here.)
