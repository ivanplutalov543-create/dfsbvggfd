from flask import Flask, render_template_string, request, jsonify, send_file, session, redirect, url_for, make_response
from werkzeug.utils import secure_filename
import os
import time
import random
import google.generativeai as genai
import io
import threading
import speech_recognition as sr
import wave
import soundfile as sf
import numpy as np
from pydub import AudioSegment
from pydub.playback import play
import pickle
import pandas as pd
import uuid
from datetime import datetime, timedelta
import telebot
from flask import session, redirect, url_for
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
import hashlib
import secrets
import base64
import requests
import asyncio
import edge_tts
from concurrent.futures import ThreadPoolExecutor
import math # Для округления минут

GEMINI_API_TOKENS = {
    'primary': "AIzaSyCjy3Agjd2Aq2icO6OcyoMfwwkaSmof5lA",  # текущий токен
    'secondary1': "AIzaSyAx4d2bZqBkcbHzMVc0P3datndehAygavE",  # замените на реальный резервный токен 1
    'secondary2': "AIzaSyARwqHrGF3Y_0a9Bp7ZhvnVMDTW8mucXxc",
    'secondary3': "AIzaSyCP4qFWhE1yM4iPx3jtcigIa4mvGMA2yJw",
}

# В разделе констант добавим
AUTH_TOKEN_EXPIRE_HOURS = 24
UNREGISTERED_CALL_LIMIT_SECONDS = 60 # 1 минута для незарегистрированных
DEFAULT_CALL_MINUTES = 10 # Минуты по умолчанию для нового пользователя
DEFAULT_AVATAR_URL = 'https://i.ibb.co/F4SGxK3m/image.png' # Новый дефолтный аватар

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

genai.configure(api_key=GEMINI_API_TOKENS['primary']) # Инициализация с основным токеном
model = genai.GenerativeModel('gemini-2.0-flash')

TELEGRAM_BOT_TOKEN = '8142715975:AAFTyIy8jU4IuMD7HrnS-YVUchBK41alphM' # Замените на ваш токен Telegram Bot
bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

USERS_DB = 'users.pkl'
CALLS_DB = 'calls.pkl'
AUTH_TOKENS_DB = 'auth_tokens_map.pkl' # Добавлено для синхронизации

def init_db():
    """Инициализирует файлы базы данных, если они не существуют."""
    if not os.path.exists(USERS_DB):
        with open(USERS_DB, 'wb') as f:
            pickle.dump({}, f)
    if not os.path.exists(CALLS_DB):
        with open(CALLS_DB, 'wb') as f:
            pickle.dump({}, f)
    if not os.path.exists(AUTH_TOKENS_DB):
        with open(AUTH_TOKENS_DB, 'wb') as f:
            pickle.dump({}, f)

init_db()

SILENCE_THRESHOLD = 500
MIN_VOICE_LENGTH = 0.5

# Загрузка данных
active_calls = {}
try:
    with open(CALLS_DB, 'rb') as f:
        active_calls = pickle.load(f)
except (EOFError, FileNotFoundError):
    active_calls = {}

users_data = {}
try:
    with open(USERS_DB, 'rb') as f:
        users_data = pickle.load(f)
except (EOFError, FileNotFoundError):
    users_data = {}

auth_tokens_map = {}
try:
    with open(AUTH_TOKENS_DB, 'rb') as f:
        auth_tokens_map = pickle.load(f)
except (EOFError, FileNotFoundError):
    auth_tokens_map = {}

telegram_call_creation_data = {} # Данные для создания звонков через бота

tts_executor = ThreadPoolExecutor(max_workers=5)

def run_async_in_thread(coro):
    """Запускает асинхронную сопрограмму в отдельном потоке."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        result = loop.run_until_complete(coro)
    finally:
        loop.close()
    return result

HTML_TEMPLATE = f"""
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>GPT-Звонки</title>
    <link rel="icon" type="image/png" https://i.ibb.co/gFHSmCNt/v.png">
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Roboto:wght@300;400;500;700&display=swap');
        
        :root {{
            --primary-color: #00ffaa;
            --secondary-color: #00aaff;
            --text-color: #ffffff;
            --error-color: #ff5555;
            --male-color: #55aaff;
            --female-color: #ff55aa;
            --button-hover: rgba(255, 255, 255, 0.1);
            --bg-color: #000000;
            --input-bg: rgba(255, 255, 255, 0.05);
            --user-message-color: rgba(255, 255, 255, 0.8);
            --ai-message-color: var(--primary-color);
            --online-status: #00ff00;
            --offline-status: #ff0000;
            --scrollbar-thumb: rgba(255, 255, 255, 0.2);
            --scrollbar-track: transparent;
            --empty-chat-text-color: rgba(0, 255, 170, 0.3); /* Green-transparent for empty chat */
        }}
        
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
            font-family: 'Roboto', sans-serif;
        }}
        
        body {{
            background-color: var(--bg-color);
            color: var(--text-color);
            height: 100vh;
            overflow: hidden;
            position: relative;
        }}
        
        .page-transition {{
            animation: fadeIn 0.3s ease-out;
        }}
        
        @keyframes fadeIn {{
            from {{ opacity: 0; transform: translateY(10px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        
        .text-transition {{
            transition: all 0.3s ease;
        }}
        
        .button-transition {{
            transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
        }}
        
        .bubble {{
            position: absolute;
            border-radius: 50%;
            filter: blur(40px);
            opacity: 0.3;
            animation: float 15s infinite ease-in-out;
            z-index: -1;
        }}
        
        @keyframes float {{
            0%, 100% {{ transform: translate(0, 0); }}
            25% {{ transform: translate(20px, 20px); }}
            50% {{ transform: translate(-20px, 10px); }}
            75% {{ transform: translate(10px, -20px); }}
        }}
        
        .header {{
            display: flex;
            align-items: center;
            padding: 15px 20px;
            cursor: pointer;
            z-index: 10;
            position: relative;
        }}
        
        .header-logo {{
            font-weight: 700;
            font-size: 18px;
            color: var(--primary-color);
        }}
        
        .header-divider {{
            height: 20px;
            width: 1px;
            background-color: rgba(255, 255, 255, 0.3);
            margin: 0 15px;
        }}
        
        .header-powered {{
            font-size: 14px;
            opacity: 0.7;
            transition: opacity 0.3s ease, max-width 0.3s ease; /* For smooth hide/show */
            max-width: 200px; /* Initial max-width to allow text */
            overflow: hidden;
            white-space: nowrap;
        }}

        .auth-button {{
            margin-left: auto;
            padding: 8px 16px;
            border-radius: 20px;
            background: linear-gradient(90deg, rgba(0, 255, 170, 0.2), rgba(0, 170, 255, 0.2));
            color: var(--text-color);
            font-size: 14px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.3s ease;
            border: none;
            display: flex;
            align-items: center;
            gap: 8px;
            overflow: hidden; /* Ensure content is clipped */
            white-space: nowrap; /* Prevent wrapping */
            text-overflow: ellipsis; /* Add ellipsis for overflowed text */
        }}
        
        .auth-button:hover {{
            background: linear-gradient(90deg, rgba(0, 255, 170, 0.3), rgba(0, 170, 255, 0.3));
        }}
        
        .user-avatar {{
            width: 32px;
            height: 32px;
            border-radius: 50%;
            object-fit: cover;
            margin-left: 10px;
        }}

        .auth-button .user-name-display {{
            opacity: 1;
            max-width: 150px; /* Adjust as needed */
            transition: opacity 0.3s ease, max-width 0.3s ease;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}

        .auth-button.mobile-collapsed .user-name-display {{
            opacity: 0;
            max-width: 0;
            padding: 0;
            margin: 0;
        }}
        
        .main-container {{
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            height: calc(100vh - 60px);
            padding: 20px;
            text-align: center;
        }}
        
        .title-container {{
            margin-bottom: 30px;
        }}
        
        .main-title {{
            font-size: 32px;
            font-weight: 700;
            margin-bottom: 10px;
            display: inline-block;
        }}
        
        .main-title-part1 {{
            color: var(--text-color);
        }}
        
        .main-title-part2 {{
            color: var(--primary-color);
        }}
        
        .typewriter {{
            display: inline-block;
            position: relative;
        }}
        
        .typewriter-text {{
            font-size: 24px;
            color: var(--primary-color);
            display: inline-block;
        }}
        
        .typewriter-cursor {{
            display: inline-block;
            width: 2px;
            height: 24px;
            background-color: var(--primary-color);
            margin-left: 5px;
            animation: blink 1s infinite;
            vertical-align: middle;
        }}
        
        @keyframes blink {{
            0%, 100% {{ opacity: 1; }}
            50% {{ opacity: 0; }}
        }}
        
        .divider {{
            width: 300px;
            height: 1px;
            background-color: rgba(255, 255, 255, 0.2);
            margin: 30px 0;
            transition: all 0.3s ease;
        }}
        
        .buttons-container {{
            display: flex;
            flex-direction: column;
            gap: 15px;
            width: 300px;
        }}
        
        .button {{
            padding: 12px 20px;
            border-radius: 25px;
            font-weight: 500;
            font-size: 16px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            transition: all 0.3s ease;
            border: none;
        }}
        
        .button-primary {{
            background-color: var(--text-color);
            color: #000000;
        }}
        
        .button-primary:hover {{
            transform: translateY(-2px);
            box-shadow: 0 5px 15px rgba(0, 255, 170, 0.3);
        }}
        
        .button-secondary {{
            background-color: transparent;
            color: var(--text-color);
            border: 1px solid var(--text-color);
        }}
        
        .button-secondary:hover {{
            background-color: var(--button-hover);
            transform: translateY(-2px);
        }}
        
        .button-icon {{
            width: 18px;
            height: 18px;
        }}
        
        /* Create call page */
        .form-container {{
            width: 100%;
            max-width: 400px;
            margin: 0 auto;
            padding: 20px;
            animation: fadeIn 0.4s ease-out;
        }}
        
        .form-title {{
            font-size: 24px;
            font-weight: 700;
            margin-bottom: 20px;
            text-align: center;
        }}
        
        .input-group {{
            margin-bottom: 20px;
            position: relative;
        }}
        
        .input-label {{
            display: block;
            margin-bottom: 8px;
            font-size: 14px;
            opacity: 0.8;
            transition: all 0.3s ease;
        }}
        
        .input-label.focused {{
            font-weight: 700;
            color: var(--primary-color);
            opacity: 1;
        }}
        
        .input-field {{
            width: 100%;
            padding: 12px 15px;
            border-radius: 10px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            background-color: var(--input-bg);
            color: var(--text-color);
            font-size: 16px;
            transition: all 0.3s ease;
        }}
        
        .input-field:focus {{
            outline: none;
            border-color: var(--primary-color);
            box-shadow: 0 0 0 2px rgba(0, 255, 170, 0.2);
        }}
        
        .input-field.error {{
            border-color: var(--error-color);
            animation: shake 0.5s;
        }}
        
        @keyframes shake {{
            0%, 100% {{ transform: translateX(0); }}
            10%, 30%, 50%, 70%, 90% {{ transform: translateX(-5px); }}
            20%, 40%, 60%, 80% {{ transform: translateX(5px); }}
        }}
        
        .gender-container {{
            margin-bottom: 20px;
        }}
        
        .gender-buttons {{
            display: flex;
            gap: 10px;
            margin-top: 8px;
            justify-content: center; /* Center the buttons */
            overflow: hidden; /* Ensure content is clipped for smooth animation */
        }}
        
        .gender-button {{
            flex: 1;
            padding: 10px;
            border-radius: 10px;
            font-weight: 500;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            transition: all 0.3s ease;
            border: none;
            transform: scale(1);
        }}
        
        .gender-button.male {{
            background-color: var(--male-color);
            color: white;
        }}
        
        .gender-button.female {{
            background-color: var(--female-color);
            color: white;
        }}
        
        .gender-button.inactive {{
            background-color: rgba(255, 255, 255, 0.1);
            color: rgba(255, 255, 255, 0.5);
            transform: scale(0.95);
        }}
        
        .gender-button.inactive:hover {{
            transform: scale(0.98);
        }}
        
        .call-button {{
            width: 100%;
            padding: 15px;
            border-radius: 10px;
            font-weight: 700;
            font-size: 18px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            transition: all 0.3s ease;
            border: none;
            background-color: var(--secondary-color);
            color: white;
        }}
        
        .call-button:hover {{
            background-color: #0088ff;
            transform: translateY(-2px);
            box-shadow: 0 5px 15px rgba(0, 170, 255, 0.3);
        }}
        
        .call-button:disabled {{
            background-color: rgba(255, 255, 255, 0.1);
            color: rgba(255, 255, 255, 0.5);
            cursor: not-allowed;
            transform: none;
            box-shadow: none;
        }}
        
        .loading-spinner {{
            width: 20px;
            height: 20px;
            border: 3px solid rgba(255, 255, 255, 0.3);
            border-radius: 50%;
            border-top-color: white;
            animation: spin 1s ease-in-out infinite;
        }}
        
        @keyframes spin {{
            to {{ transform: rotate(360deg); }}
        }}
        
        /* Loading page for call initiation */
        .call-initiating-container {{
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            height: 100vh;
            text-align: center;
        }}
        
        .call-initiating-spinner {{
            width: 60px;
            height: 60px;
            border: 5px solid rgba(255, 255, 255, 0.1);
            border-radius: 50%;
            border-top-color: var(--primary-color);
            animation: spin 1s linear infinite;
            margin-bottom: 30px;
            position: relative;
        }}
        
        .call-initiating-text {{
            font-size: 18px;
            margin-top: 20px;
            color: var(--primary-color);
            transition: all 0.3s ease;
        }}

        /* Call page */
        .call-page {{
            display: flex;
            flex-direction: column;
            height: 100vh;
            padding: 20px;
        }}
        
        .call-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 30px;
            z-index: 10;
            position: relative;
        }}
        
        .call-title {{
            font-size: 20px;
            font-weight: 700;
        }}
        
        .call-time {{
            font-size: 16px;
            opacity: 0.8;
        }}
        
        .call-content {{
            flex: 1;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            height: calc(100% - 60px);
        }}
        
        .call-avatars {{
            display: flex;
            justify-content: center; /* Center alignment for avatars */
            align-items: flex-end;
            gap: 60px;
            position: relative;
            margin-bottom: 30px;
            margin-top: 20px; 
        }}
        
        .avatar-container {{
            position: relative;
            text-align: center;
            z-index: 2; /* Ensure avatars are above lava lamp effect */
        }}

        .avatar-border {{
            position: absolute;
            top: -3px; /* Align with avatar top */
            left: -3px; /* Align with avatar left */
            width: 126px; /* 120px avatar + 2*3px border */
            height: 126px;
            border-radius: 50%;
            border: 3px solid transparent;
            transition: border-color 0.1s ease-in-out;
            z-index: 1; /* Behind avatar */
        }}
        
        .avatar-container.speaking .avatar-border {{
            border-color: var(--primary-color); /* Green border when speaking */
            box-shadow: 0 0 15px var(--primary-color); /* Add glow effect */
        }}
        
        .avatar {{
            width: 120px;
            height: 120px;
            border-radius: 50%;
            object-fit: cover;
            position: relative;
            z-index: 2;
        }}
        
        .avatar-name {{
            text-align: center;
            margin-top: 10px;
            font-size: 16px;
            transition: all 0.3s ease;
        }}
        
        .avatar-name.active {{
            font-weight: 700;
            color: var(--primary-color);
            transform: scale(1.05);
        }}
        
        .status-text {{
            text-align: center;
            font-size: 14px;
            color: var(--primary-color);
            margin-top: 10px;
            height: 20px;
            animation: pulse 2s infinite;
            display: block; /* Always visible but can be empty */
        }}
        
        @keyframes pulse {{
            0%, 100% {{ opacity: 1; }}
            50% {{ opacity: 0.6; }}
        }}
        
        .call-controls {{
            display: flex;
            justify-content: center;
            align-items: center;
            gap: 20px;
            background-color: rgba(255, 255, 255, 0.1);
            border-radius: 30px;
            padding: 15px 30px;
            margin-top: auto;
            margin-bottom: 20px;
            position: relative;
            z-index: 10;
            /* Adjust width to content with small padding */
            width: fit-content; 
            margin-left: auto;
            margin-right: auto;
        }}
        
        .control-button {{
            width: 50px;
            height: 50px;
            border-radius: 50%;
            display: flex;
            justify-content: center;
            align-items: center;
            cursor: pointer;
            transition: all 0.3s ease;
            background-color: rgba(255, 255, 255, 0.1);
            border: none;
        }}
        
        .control-button:hover {{
            background-color: rgba(255, 255, 255, 0.2);
        }}
        
        .control-button.active {{
            background-color: var(--primary-color);
        }}
        
        .control-button.active:hover {{
            background-color: #00e69b;
        }}

        /* Mic button remains same size */
        .control-button.mic-toggle {{
            transform: scale(1);
            box-shadow: none;
        }}
        
        .control-button.end-call {{
            background-color: #ff5555;
            color: white; /* Ensure icon is white */
        }}
        
        .control-button.end-call:hover {{
            background-color: #ff3333;
            transform: scale(1.1);
        }}
        
        .control-icon {{
            width: 24px;
            height: 24px;
            filter: brightness(0) invert(1); /* Make it white */
            transition: opacity 0.3s ease-out;
        }}

        .control-icon.black-fill {{
            filter: brightness(0) invert(0); /* Make it black */
        }}
        
        .control-icon.hidden {{
            opacity: 0;
        }}

        /* Chat container */
        .chat-wrapper {{
            flex: 1;
            display: flex;
            flex-direction: column;
            position: relative;
            margin: 20px 0;
            transition: all 0.3s ease-out;
            min-height: 120px; /* Minimum height for input field only */
            z-index: 5;
        }}

        .chat-container {{
            flex: 1;
            display: flex;
            flex-direction: column;
            padding: 20px;
            border: 2px dashed var(--primary-color);
            border-radius: 15px;
            background-color: rgba(0, 0, 0, 0.3);
            overflow: hidden;
            position: relative;
            height: 100%; /* Fill available space */
            transition: all 0.3s ease-out;
        }}
        
        .chat-messages {{
            flex: 1;
            overflow-y: auto;
            padding-right: 10px;
            scroll-behavior: smooth;
            opacity: 1;
            transition: opacity 0.3s ease-out;
            position: relative; /* For absolute positioning of empty message */
        }}
        
        /* Empty chat message styling */
        .empty-chat-message {{
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            font-size: 24px;
            font-weight: bold;
            color: var(--empty-chat-text-color);
            text-align: center;
            pointer-events: none; /* Allows clicks to pass through */
            z-index: 0;
        }}

        /* Custom scrollbar */
        .chat-messages::-webkit-scrollbar {{
            width: 6px;
        }}
        
        .chat-messages::-webkit-scrollbar-track {{
            background: var(--scrollbar-track);
        }}
        
        .chat-messages::-webkit-scrollbar-thumb {{
            background-color: var(--scrollbar-thumb);
            border-radius: 3px;
        }}
        
        .message {{
            margin-bottom: 15px;
            padding: 10px 15px;
            border-radius: 12px;
            max-width: 80%;
            word-wrap: break-word;
            animation: messageIn 0.3s ease-out;
            position: relative;
        }}
        
        @keyframes messageIn {{
            from {{ opacity: 0; transform: translateY(10px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        
        .user-message {{
            background-color: rgba(255, 255, 255, 0.1);
            color: var(--user-message-color);
            margin-left: auto;
            border-bottom-right-radius: 4px;
        }}
        
        .ai-message {{
            background-color: rgba(0, 255, 170, 0.1);
            color: var(--ai-message-color);
            margin-right: auto;
            border-bottom-left-radius: 4px;
        }}
        
        .message-time {{
            font-size: 10px;
            opacity: 0.6;
            margin-top: 4px;
            text-align: right;
        }}
        
        .chat-input-container {{
            display: flex;
            gap: 10px;
            margin-top: 15px;
            width: 100%;
            position: relative;
            z-index: 10; /* Ensure input and send button are above collapsed chat */
        }}
        
        .chat-input {{
            flex: 1;
            padding: 12px 15px;
            border-radius: 25px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            background-color: var(--input-bg);
            color: var(--text-color);
            font-size: 14px;
            transition: all 0.3s ease;
        }}
        
        .chat-input:focus {{
            outline: none;
            border-color: var(--primary-color);
            box-shadow: 0 0 0 2px rgba(0, 255, 170, 0.2);
        }}
        
        .send-button {{
            width: 44px;
            height: 44px;
            border-radius: 50%;
            background-color: var(--primary-color);
            color: #000;
            border: none;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: all 0.3s ease;
        }}
        
        .send-button:hover {{
            background-color: #00e69b;
            transform: scale(1.05);
        }}
        
        .send-icon {{
            width: 20px;
            height: 20px;
            filter: brightness(0) invert(1); /* Make it white */
        }}
        
        /* General modal styles */
        .modal-overlay {{
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background-color: rgba(0, 0, 0, 0.7);
            display: flex;
            justify-content: center;
            align-items: center;
            z-index: 100;
            backdrop-filter: blur(5px);
            opacity: 0;
            transition: opacity 0.3s ease;
        }}

        .modal-overlay.show {{
            opacity: 1;
        }}

        .modal-content {{
            background-color: #222222;
            border-radius: 15px;
            padding: 25px;
            width: 90%;
            max-width: 400px;
            position: relative;
            text-align: center;
            transform: translateY(20px);
            opacity: 0;
            transition: transform 0.3s ease, opacity 0.3s ease;
        }}

        .modal-overlay.show .modal-content {{
            transform: translateY(0);
            opacity: 1;
        }}

        .modal-close {{
            position: absolute;
            top: 15px;
            right: 15px;
            width: 24px;
            height: 24px;
            cursor: pointer;
            opacity: 0.7;
            transition: opacity 0.3s ease;
        }}
        
        .modal-close:hover {{
            opacity: 1;
        }}
        
        .modal-close::before, .modal-close::after {{
            content: '';
            position: absolute;
            top: 50%;
            left: 50%;
            width: 16px;
            height: 2px;
            background-color: white;
        }}
        
        .modal-close::before {{
            transform: translate(-50%, -50%) rotate(45deg);
        }}
        
        .modal-close::after {{
            transform: translate(-50%, -50%) rotate(-45deg);
        }}
        
        .modal-title {{
            font-size: 20px;
            font-weight: 700;
            margin-bottom: 15px;
            text-align: center;
            color: var(--primary-color);
        }}

        .modal-content p {{
            margin-bottom: 20px;
            font-size: 15px;
            color: var(--text-color);
        }}
        
        .feedback-input {{
            width: 100%;
            padding: 12px 15px;
            border-radius: 10px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            background-color: rgba(255, 255, 255, 0.05);
            color: var(--text-color);
            font-size: 16px;
            margin-bottom: 20px;
            min-height: 100px;
            resize: none;
        }}
        
        .feedback-input:focus {{
            outline: none;
            border-color: var(--primary-color);
        }}
        
        .feedback-submit {{
            width: 100%;
            padding: 12px;
            border-radius: 10px;
            font-weight: 500;
            font-size: 16px;
            cursor: pointer;
            background-color: var(--primary-color);
            color: #000000;
            border: none;
            transition: all 0.3s ease;
        }}
        
        .feedback-submit:hover {{
            background-color: #00e69b;
            transform: translateY(-2px);
        }}
        
        .thank-you-message {{
            text-align: center;
            font-size: 16px;
            margin-top: 20px;
            color: var(--primary-color);
            animation: fadeIn 0.5s ease;
        }}

        /* Telegram auth modal */
        .telegram-modal {{
            text-align: center;
        }}
        
        .telegram-logo {{
            width: 80px;
            height: 80px;
            margin-bottom: 20px;
        }}
        
        .telegram-button {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 12px 24px;
            background-color: #0088cc;
            color: white;
            border-radius: 10px;
            font-weight: 500;
            text-decoration: none;
            margin-top: 20px;
            transition: all 0.3s ease;
        }}
        
        .telegram-button:hover {{
            background-color: #0077b3;
            transform: translateY(-2px);
        }}
        
        .telegram-icon {{
            width: 20px;
            height: 20px;
            margin-right: 10px;
        }}

        /* 404 Page Styling */
        .not-found-container {{
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            height: 100vh;
            background-color: var(--bg-color);
            color: var(--text-color);
            position: relative;
            overflow: hidden;
        }}

        .not-found-container .bubble {{ /* Ensure bubbles are visible on 404 page */
            filter: blur(60px);
            opacity: 0.4;
        }}

        .not-found-title {{
            font-size: 100px;
            font-weight: 700;
            color: rgba(255, 255, 255, 0.4); /* Blurry white */
            text-shadow: 0 0 30px rgba(255, 255, 255, 0.5); /* Soft glow */
            margin-bottom: 20px;
        }}

        .not-found-divider {{
            width: 200px;
            height: 2px;
            background: linear-gradient(90deg, transparent, rgba(0, 255, 170, 0.5), rgba(0, 170, 255, 0.5), transparent);
            margin-bottom: 20px;
        }}

        .not-found-text {{
            font-size: 24px;
            color: var(--primary-color);
            margin-bottom: 30px;
        }}

        .not-found-button {{
            padding: 15px 30px;
            border-radius: 30px;
            background: linear-gradient(45deg, rgba(255, 255, 255, 0.2), rgba(255, 255, 255, 0.1));
            color: rgba(255, 255, 255, 0.8);
            font-size: 18px;
            font-weight: 600;
            border: 2px solid rgba(255, 255, 255, 0.3);
            text-decoration: none;
            backdrop-filter: blur(5px);
            transition: all 0.3s ease;
            box-shadow: 0 5px 20px rgba(0, 0, 0, 0.4);
        }}
        .not-found-button:hover {{
            background: linear-gradient(45deg, rgba(255, 255, 255, 0.3), rgba(255, 255, 255, 0.2));
            box-shadow: 0 8px 25px rgba(0, 0, 0, 0.6);
            transform: translateY(-3px);
        }}

        /* New style for minutes display */
        .minutes-balance-display {{
            background-color: transparent;
            border: 1px dashed var(--primary-color);
            color: var(--primary-color);
            padding: 5px 10px;
            border-radius: 10px;
            display: inline-block;
            margin-left: 5px; /* Add some space from username */
            font-weight: 500;
        }}

@media (max-width: 768px) {{
    body {{
        overflow: hidden;
        touch-action: none;
        position: fixed;
        width: 100%;
        height: 100%;
    }}
    
    /* Center modals on mobile */
    .modal-content {{
        width: 95%;
        max-width: 95%;
        margin: 0 auto;
    }}
    
    /* Adjust chat container for mobile */
    .chat-container {{
        max-height: 40vh;
    }}
    
    /* Fix input field width on mobile */
    .chat-input-container {{
        width: 95%;
        margin: 10px auto;
    }}

    /* Hide header-divider and header-powered on mobile */
    .header-divider, .header-powered {{
        display: none;
    }}

    /* Ensure auth-button is nowrap on mobile */
    .auth-button {{
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        padding: 8px; /* Smaller padding on mobile */
    }}
    
    .auth-button .user-name-display {{
        opacity: 0;
        width: 0;
        overflow: hidden;
        white-space: nowrap;
        transition: opacity 0.3s ease, width 0.3s ease;
    }}

    .auth-button.mobile-expanded .user-name-display {{
        opacity: 1;
        width: auto; /* Allow content to dictate width */
        max-width: 150px; /* Constrain if necessary */
        padding-right: 8px; /* Add some space if needed */
    }}
}}

@media (min-width: 769px) {{
    .chat-wrapper {{
        max-width: 600px;
        margin: 20px auto;
    }}
    
    .chat-container {{
        width: 100%;
        max-width: 600px;
    }}
    
    .chat-input-container {{
        max-width: 600px;
        margin: 15px auto;
    }}
}}

    </style>
</head>
<body>
    <div id="app"></div>

    <script>
        // Global state
        const state = {{
            currentPage: 'home',
            callData: {{
                aiName: '',
                callName: '',
                gender: 'male',
                callId: null
            }},
            typewriterTexts: [
                'общайтесь с ai в звонке',
                'инновационно и бесплатно',
                'помощь в любых вопросах',
                'новый, уникальный проект!'
            ],
            currentTypewriterText: 0,
            callTime: 0,
            callTimer: null,
            aiSpeaking: false,
            userSpeaking: false,
            feedbackSubmitted: false,
            isMuted: true, // Default to muted
            statusMessage: '',
            messages: [],
            userData: {{
                isAuthenticated: false,
                name: 'Гость',
                avatar: '{DEFAULT_AVATAR_URL}', // Default avatar
                telegramId: null,
                minutesBalance: 0
            }},
            audioContext: null,
            audioStream: null,
            mediaRecorder: null,
            audioChunks: [],
            currentAudio: null,
            isProcessingSpeech: false, // Flag for speech recognition processing
            isProcessingAIResponse: false, // Flag for AI response generation
            recognition: null, // Web Speech Recognition API
            recognitionTimeout: null, // Timeout for stopping recognition
            expandSoundInterval: null, // Interval for expand.mp3 sound
            expandAudio: null, // Audio object for expand.mp3
            deafenAudio: null, // Audio object for deafen.mp3
            unregisteredCallStartTime: null, // Время начала звонка для незарегистрированных
            modalShown: false, // Flag to prevent multiple modals
            mobileAuthButtonExpanded: false // State for mobile auth button
        }};

        // DOM elements
        const app = document.getElementById('app');

        // Typewriter effect
        let typewriterInterval;
        let currentChar = 0;
        let isDeleting = false;
        let currentText = '';
        
        // Background bubbles
        const bubbleColors = ['#00ffaa', '#00aaff', '#00ffcc', '#00ccff'];

        // Base64 Audio data for expand.mp3 and deafen.mp3
        const EXPAND_SOUND_BASE64 = "data:audio/mpeg;base64,SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjU4LjM1LjEwMAAAAAAAAAAAAAAA//tExAAAAFwAAAAVeQlVNBQKwAABCJAAAoYAAAMgQAAA3gABJ2gAE+4ACN9AAQ4gADmNAAEc4ABrDgAQwwAEE4AAHhgAEOwAD8CAAD4YABD2AABGAAAEwwAAtEAANh4AAC4AAC0QAB3gAAQoAADzCAAD4QAABEgAA2qAADxMAAAkAAAwkAAAKAAAAPwAAACgAAABCAAAAUwAAAGMAAAAgAAAABAAAB9QAAANAAAAAoAAAANAAAAEgAAAAAAAAAAAAAAAJ3+0XQBEAAgAAQAAAAAAA1ABgAAAYgAAAAAAAABlAAAAAASxAgAAPAAAAQAAAAAAAHAAAAAAAgAAAABBAAAAAAAEIAAAAAAAAAAAAAAA=="; // Placeholder for expand.mp3
        const DEAFEN_SOUND_BASE64 = "data:audio/mpeg;base64,SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjU4LjM1LjEwMAAAAAAAAAAAAAAA//tExAAAAFwAAAAVeQlVNBQKwAABCJAAAoYAAAMgQAAA3gABJ2gAE+4ACN9AAQ4gADmNAAEc4ABrDgAQwwAEE4AAHhgAEOwAD8CAAD4YABD2AABGAAAEwwAAtEAANh4AAC4AAC0QAB3gAAQoAADzCAAD4QAABEgAA2qAADxMAAAkAAAwkAAAKAAAAPwAAACgAAABCAAAAUwAAAGMAAAAgAAAABAAAB9QAAANAAAAAoAAAANAAAAEgAAAAAAAAAAAAAAAJ3+0XQBEAAgAAQAAAAAAA1ABgAAAYgAAAAAAAABlAAAAAASxAgAAPAAAAQAAAAAAAHAAAAAAAgAAAABBAAAAAAAEIAAAAAAAAAAAAAAA=="; // Placeholder for deafen.mp3
        
        // Audio playback functions
        function playExpandSound() {{
            if (!state.expandAudio) {{
                state.expandAudio = new Audio(EXPAND_SOUND_BASE64);
                state.expandAudio.loop = true;
            }}
            state.expandAudio.play().catch(e => console.error("Error playing expand sound:", e));
        }}

        function stopExpandSound() {{
            if (state.expandAudio) {{
                state.expandAudio.pause();
                state.expandAudio.currentTime = 0;
            }}
            if (state.expandSoundInterval) {{
                clearInterval(state.expandSoundInterval);
                state.expandSoundInterval = null;
            }}
        }}

        function playDeafenSound() {{
            if (!state.deafenAudio) {{
                state.deafenAudio = new Audio(DEAFEN_SOUND_BASE64);
            }}
            state.deafenAudio.play().catch(e => console.error("Error playing deafen sound:", e));
        }}

        // Helper to format minutes with correct declension
        function formatMinutesDeclension(minutes) {{
            minutes = parseInt(minutes); // Ensure it's an integer
            if (isNaN(minutes)) return "0 минут";

            let absMinutes = Math.abs(minutes);
            let lastDigit = absMinutes % 10;
            let lastTwoDigits = absMinutes % 100;

            if (lastDigit === 1 && lastTwoDigits !== 11) {{
                return `${{minutes}} минута`;
            }} else if ([2, 3, 4].includes(lastDigit) && ![12, 13, 14].includes(lastTwoDigits)) {{
                return `${{minutes}} минуты`;
            }} else {{
                return `${{minutes}} минут`;
            }}
        }}

        // Initialize the app
        function init() {{
            // Check if user is authenticated via URL parameters first (Telegram callback)
            const urlParams = new URLSearchParams(window.location.search);
            const telegramToken = urlParams.get('token');
            const callIdFromUrl = urlParams.get('call_id'); // Check for call_id in URL for direct link from Telegram


            if (telegramToken) {{
                fetch('/check-auth', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                    }},
                    body: JSON.stringify({{ token: telegramToken }})
                }})
                .then(response => response.json())
                .then(data => {{
                    if (data.authenticated) {{
                        state.userData = {{
                            isAuthenticated: true,
                            name: data.user.name,
                            avatar: data.user.avatar,
                            telegramId: data.user.telegramId,
                            minutesBalance: data.user.minutes_balance
                        }};
                        localStorage.setItem('authToken', telegramToken); // Store token for future visits
                        // Clean up URL
                        window.history.replaceState({{}}, document.title, window.location.pathname);
                        if (callIdFromUrl) {{
                            navigateTo('call', callIdFromUrl);
                        }} else {{
                            renderPage();
                        }}
                    }} else {{
                        renderPage();
                    }}
                }})
                .catch(() => renderPage());
            }} else {{
                // Then check localStorage
                const authToken = localStorage.getItem('authToken');
                if (authToken) {{
                    fetch('/check-auth', {{
                        method: 'POST',
                        headers: {{
                            'Content-Type': 'application/json',
                        }},
                        body: JSON.stringify({{ token: authToken }})
                    }})
                    .then(response => response.json())
                    .then(data => {{
                        if (data.authenticated) {{
                            state.userData = {{
                                isAuthenticated: true,
                                name: data.user.name,
                                avatar: data.user.avatar,
                                telegramId: data.user.telegramId,
                                minutesBalance: data.user.minutes_balance
                            }};
                        }}
                        // Handle direct call link from Telegram if present
                        if (window.location.pathname.startsWith('/call/') && !state.callData.callId) {{
                            const pathSegments = window.location.pathname.split('/');
                            if (pathSegments.length > 2 && pathSegments[2]) {{
                                navigateTo('call', pathSegments[2]);
                            }} else {{
                                renderPage();
                            }}
                        }} else {{
                            renderPage();
                        }}
                    }})
                    .catch(() => renderPage());
                }} else {{
                    // Check if current path is a call page for direct access
                    if (window.location.pathname.startsWith('/call/') && !state.callData.callId) {{
                        const pathSegments = window.location.pathname.split('/');
                        if (pathSegments.length > 2 && pathSegments[2]) {{
                            navigateTo('call', pathSegments[2]);
                        }} else {{
                            renderPage();
                        }}
                    }} else {{
                        renderPage();
                    }}
                }}
            }}
            
            createBubbles();
            startTypewriter();
            
            // Handle back button
            window.addEventListener('popstate', () => {{
                const path = window.location.pathname;
                if (path === '/') {{
                    state.currentPage = 'home';
                }} else if (path === '/create-call') {{
                    state.currentPage = 'createCall';
                }} else if (path.startsWith('/call/')) {{
                    state.currentPage = 'call';
                    state.callData.callId = path.split('/')[2];
                }} else if (path === '/404') {{
                    state.currentPage = 'notFound';
                }}
                renderPage();
            }});

            // Add beforeunload listener to handle page refresh/close
            window.addEventListener('beforeunload', () => {{
                // If a call is active when the user navigates away or refreshes
                if (state.currentPage === 'call' && state.callData.callId) {{
                    // Use sendBeacon to ensure the request is sent even if the page is closing
                    const payload = JSON.stringify({{
                        elapsed_seconds: state.callTime
                    }});
                    navigator.sendBeacon(`/end_and_delete_call/${{state.callData.callId}}`, new Blob([payload], {{type : 'application/json'}}));
                }}
            }});
            
            // Initialize audio context
            try {{
                state.audioContext = new (window.AudioContext || window.webkitAudioContext)();
            }} catch (e) {{
                console.error('Web Audio API not supported', e);
                setStatusMessage('Web Audio API не поддерживается вашим браузером.');
                setTimeout(() => setStatusMessage(''), 3000);
            }}
            
            // Initialize Web Speech Recognition
            if ('webkitSpeechRecognition' in window) {{
                state.recognition = new webkitSpeechRecognition();
                state.recognition.continuous = true;
                state.recognition.interimResults = false;
                state.recognition.lang = 'ru-RU';

                state.recognition.onstart = () => {{
                    // console.log('Speech recognition started');
                    state.isProcessingSpeech = true;
                    setStatusMessage('Слушаю...');
                    state.userSpeaking = true;
                    updateAvatars();
                }};

                state.recognition.onresult = (event) => {{
                    const last = event.results.length - 1;
                    const transcript = event.results[last][0].transcript;
                    if (transcript.trim() !== '') {{ // Only process non-empty transcripts
                        addUserMessage(transcript);
                        processUserInput(transcript);
                    }}
                    state.isProcessingSpeech = false;
                    setStatusMessage('');
                    clearTimeout(state.recognitionTimeout); // Clear previous timeout
                    // Set a new timeout to stop recognition if no new speech is detected
                    state.recognitionTimeout = setTimeout(() => {{
                        // console.log('No speech detected for a while, stopping recognition temporarily');
                        if (!state.isMuted) {{ // Only stop if microphone is still on
                            stopWebSpeechRecognition(); // Stop to reset, onend will restart if mic is active
                        }}
                    }}, 3000); // Stop after 3 seconds of silence
                }};

                state.recognition.onerror = (event) => {{
                    console.error('Speech recognition error:', event.error);
                    setStatusMessage('Ошибка распознавания.');
                    setTimeout(() => setStatusMessage(''), 2000);
                    state.isProcessingSpeech = false;
                    state.userSpeaking = false;
                    updateAvatars();
                    clearTimeout(state.recognitionTimeout);
                    if (!state.isMuted && !state.isProcessingAIResponse && state.currentPage === 'call' && (!state.currentAudio || state.currentAudio.paused)) {{
                        // Try to restart only if mic is still active and AI is not speaking and no audio playing
                        console.log('Restarting recognition due to error...');
                        stopWebSpeechRecognition();
                        startWebSpeechRecognition();
                    }}
                }};

                state.recognition.onend = () => {{
                    // console.log('Speech recognition ended');
                    state.isProcessingSpeech = false;
                    state.userSpeaking = false;
                    updateAvatars();
                    // If mic is not muted, and AI is not speaking, and we are on the call page, restart recognition
                    if (!state.isMuted && !state.isProcessingAIResponse && state.currentPage === 'call' && (!state.currentAudio || state.currentAudio.paused)) {{
                        // console.log('Speech recognition ended, restarting if mic is active and AI is not speaking');
                        startWebSpeechRecognition();
                    }} else if (state.isMuted) {{
                        setStatusMessage(''); // Clear status if microphone is turned off by user
                    }}
                }};
            }} else {{
                console.warn('Web Speech Recognition API not supported in this browser.');
                setStatusMessage('Распознавание речи не поддерживается.');
                setTimeout(() => setStatusMessage(''), 3000);
            }}
        }}
        
        // Create background bubbles
        function createBubbles() {{
            for (let i = 0; i < 8; i++) {{
                const bubble = document.createElement('div');
                bubble.className = 'bubble';
                
                const size = Math.random() * 200 + 100;
                const color = bubbleColors[Math.floor(Math.random() * bubbleColors.length)];
                
                bubble.style.width = `${{size}}px`;
                bubble.style.height = `${{size}}px`;
                bubble.style.background = color;
                bubble.style.left = `${{Math.random() * 100}}%`;
                bubble.style.top = `${{Math.random() * 100}}%`;
                bubble.style.animationDuration = `${{Math.random() * 20 + 10}}s`;
                bubble.style.animationDelay = `${{Math.random() * 5}}s`;
                
                document.body.appendChild(bubble);
            }}
        }}
        
        // Typewriter effect
        function startTypewriter() {{
            // Clear existing interval if any to prevent multiple intervals
            if (typewriterInterval) {{
                clearInterval(typewriterInterval);
            }}
            typewriterInterval = setInterval(typewriter, 100);
        }}
        
        function typewriter() {{
            const fullText = state.typewriterTexts[state.currentTypewriterText];
            const typewriterElement = document.querySelector('.typewriter-text');
            
            if (!typewriterElement) {{
                clearInterval(typewriterInterval);
                typewriterInterval = null; // Clear the interval ID
                return;
            }}
            
            if (isDeleting) {{
                currentText = fullText.substring(0, currentChar - 1);
                currentChar--;
                
                if (currentChar === 0) {{
                    isDeleting = false;
                    state.currentTypewriterText = (state.currentTypewriterText + 1) % state.typewriterTexts.length;
                }}
            }} else {{
                currentText = fullText.substring(0, currentChar + 1);
                currentChar++;
                
                if (currentText === fullText) {{
                    setTimeout(() => {{
                        isDeleting = true;
                    }}, 2000);
                }}
            }}
            
            typewriterElement.textContent = currentText;
        }}
        
        // Navigation
        function navigateTo(page, callId = null) {{
            state.currentPage = page;
            let path = `/${{page === 'home' ? '' : page}}`;
            if (page === 'call' && callId) {{
                path = `/call/${{callId}}`;
                state.callData.callId = callId;
            }} else if (page === 'notFound') {{
                path = '/404';
            }}
            history.pushState({{}}, '', path);
            renderPage();
        }}
        
        function goHome() {{
            navigateTo('home');
            // Clean up call state if returning from a call
            if (state.callTimer) {{
                clearInterval(state.callTimer);
                state.callTimer = null;
            }}
            if (state.currentAudio) {{
                state.currentAudio.pause();
                state.currentAudio.src = '';
                state.currentAudio = null;
            }}
            if (state.recognition) {{
                stopWebSpeechRecognition();
            }}
            stopExpandSound(); // Stop expand sound when going home
            playDeafenSound(); // Play deafen sound once when disconnecting

            state.isMuted = true; // Reset mute state
            state.aiSpeaking = false;
            state.userSpeaking = false;
            state.statusMessage = '';
            state.messages = [];
            state.isProcessingSpeech = false;
            state.isProcessingAIResponse = false;
            state.unregisteredCallStartTime = null; // Reset for unregistered users
            state.modalShown = false; // Reset modal flag
            state.mobileAuthButtonExpanded = false; // Reset mobile auth button state
        }}
        
        // Render pages
        function renderPage() {{
            switch (state.currentPage) {{
                case 'home':
                    renderHomePage();
                    break;
                case 'createCall':
                    renderCreateCallPage();
                    break;
                case 'call':
                    renderCallPage();
                    break;
                case 'notFound':
                    renderNotFoundPage();
                    break;
                default:
                    // Check URL path on initial load or refresh for direct deep links
                    const path = window.location.pathname;
                    if (path.startsWith('/call/')) {{
                        const callId = path.split('/')[2];
                        if (callId) {{
                            state.currentPage = 'call';
                            state.callData.callId = callId;
                            renderCallPage();
                        }} else {{
                            navigateTo('notFound');
                        }}
                    }} else if (path === '/create-call') {{
                        state.currentPage = 'createCall';
                        renderCreateCallPage();
                    }} else if (path === '/404') {{
                        state.currentPage = 'notFound';
                        renderNotFoundPage();
                    }}
                    else {{
                        renderHomePage();
                    }}
            }}
            // Ensure bubbles are always present, but their blur/opacity can change based on page
            document.querySelectorAll('.bubble').forEach(bubble => {{
                if (state.currentPage === 'notFound') {{
                    bubble.style.filter = 'blur(60px)';
                    bubble.style.opacity = '0.4';
                }} else {{
                    bubble.style.filter = 'blur(40px)';
                    bubble.style.opacity = '0.3';
                }}
            }});
        }}
        
        function renderHomePage() {{
            app.innerHTML = `
                <div class="header" onclick="goHome()">
                    <div class="header-logo">Gpt-Звонки</div>
                    <div class="header-divider"></div>
                    <div class="header-powered">powered with MetaOne</div>
                    ${{state.userData.isAuthenticated ? `
                        <div class="auth-button ${{state.mobileAuthButtonExpanded ? 'mobile-expanded' : 'mobile-collapsed'}}" onclick="handleAuthButtonClick(event)">
                            <span class="user-name-display">${{state.userData.name}}</span>
                            <span class="minutes-balance-display">${{formatMinutesDeclension(state.userData.minutesBalance)}}</span>
                            <img src="${{state.userData.avatar}}" class="user-avatar" alt="User Avatar">
                        </div>
                    ` : `
                        <button class="auth-button" onclick="showTelegramAuth()">
                            <svg class="telegram-icon" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                                <path d="M12 2C6.48 2 2 6.48 2 12C2 17.52 6.48 22 12 22C17.52 22 22 17.52 22 12C22 6.48 17.52 2 12 2ZM16.64 8.8C16.49 10.38 15.84 14.22 15.51 15.99C15.37 16.74 15.09 16.99 14.83 17.02C14.25 17.07 13.81 16.64 13.25 16.27C12.37 15.69 11.87 15.33 11.02 14.77C10.03 14.12 10.67 13.76 11.24 13.18C11.39 13.03 13.95 10.7 14 10.49C14.0069 10.4582 14.006 10.4252 13.9973 10.3938C13.9886 10.3624 13.9724 10.3337 13.95 10.31C13.89 10.26 13.81 10.28 13.74 10.29C13.65 10.31 12.25 11.24 9.52 13.08C9.12 13.35 8.76 13.49 8.44 13.48C8.08 13.47 7.4 13.28 6.89 13.11C6.26 12.91 5.77 12.8 5.81 12.45C5.83 12.27 6.08 12.09 6.55 11.9C9.47 10.63 11.41 9.79 12.38 9.39C15.16 8.23 15.73 8.03 16.11 8.03C16.19 8.03 16.38 8.05 16.5 8.15C16.6 8.23 16.63 8.34 16.64 8.42C16.63 8.48 16.65 8.66 16.64 8.8Z" fill="currentColor"/>
                            </svg>
                            Войти
                        </button>
                    `}}
                </div>
                
                <div class="main-container page-transition">
                    <div class="title-container">
                        <h1 class="main-title">
                            <span class="main-title-part1">Gpt-Звонки — </span>
                            <span class="main-title-part2 typewriter">
                                <span class="typewriter-text"></span>
                                <span class="typewriter-cursor"></span>
                            </span>
                        </h1>
                    </div>
                    
                    <div class="divider"></div>
                    
                    <div class="buttons-container">
                        <button class="button button-primary" onclick="navigateTo('createCall')">
                            <img src="https://i.ibb.co/wZ3sNfTs/image.png" alt="Call Icon" class="button-icon" style="filter: brightness(0) invert(0);">
                            Создать звонок
                        </button>
                        <button class="button button-secondary" onclick="window.open('https://t.me/l_Roman8', '_blank')">
                            <img src="https://i.ibb.co/Mxc6PPsk/help.png" alt="Feedback Icon" class="button-icon" style="filter: brightness(0) invert(1);">
                            Обратная связь
                        </button>
                    </div>
                </div>
            `;
            
            // Restart typewriter if it was stopped
            startTypewriter();
        }}
        
        function renderCreateCallPage() {{
            app.innerHTML = `
                <div class="header" onclick="goHome()">
                    <div class="header-logo">Gpt-Звонки</div>
                    <div class="header-divider"></div>
                    <div class="header-powered">powered with MetaOne</div>
                    ${{state.userData.isAuthenticated ? `
                        <div class="auth-button ${{state.mobileAuthButtonExpanded ? 'mobile-expanded' : 'mobile-collapsed'}}" onclick="handleAuthButtonClick(event)">
                            <span class="user-name-display">${{state.userData.name}}</span>
                            <span class="minutes-balance-display">${{formatMinutesDeclension(state.userData.minutesBalance)}}</span>
                            <img src="${{state.userData.avatar}}" class="user-avatar" alt="User Avatar">
                        </div>
                    ` : `
                        <button class="auth-button" onclick="showTelegramAuth()">
                            <svg class="telegram-icon" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                                <path d="M12 2C6.48 2 2 6.48 2 12C2 17.52 6.48 22 12 22C17.52 22 22 17.52 22 12C22 6.48 17.52 2 12 2ZM16.64 8.8C16.49 10.38 15.84 14.22 15.51 15.99C15.37 16.74 15.09 16.99 14.83 17.02C14.25 17.07 13.81 16.64 13.25 16.27C12.37 15.69 11.87 15.33 11.02 14.77C10.03 14.12 10.67 13.76 11.24 13.18C11.39 13.03 13.95 10.7 14 10.49C14.0069 10.4582 14.006 10.4252 13.9973 10.3938C13.9886 10.3624 13.9724 10.3337 13.95 10.31C13.89 10.26 13.81 10.28 13.74 10.29C13.65 10.31 12.25 11.24 9.52 13.08C9.12 13.35 8.76 13.49 8.44 13.48C8.08 13.47 7.4 13.28 6.89 13.11C6.26 12.91 5.77 12.8 5.81 12.45C5.83 12.27 6.08 12.09 6.55 11.9C9.47 10.63 11.41 9.79 12.38 9.39C15.16 8.23 15.73 8.03 16.11 8.03C16.19 8.03 16.38 8.05 16.5 8.15C16.6 8.23 16.63 8.34 16.64 8.42C16.63 8.48 16.65 8.66 16.64 8.8Z" fill="currentColor"/>
                            </svg>
                            Войти
                        </button>
                    `}}
                </div>
                
                <div class="form-container page-transition">
                    <h1 class="form-title">Создать звонок с AI</h1>
                    
                    <div class="input-group">
                        <label class="input-label ${{state.callData.aiName ? 'focused' : ''}}" for="aiName">Имя для AI</label>
                        <input type="text" class="input-field" id="aiName" placeholder="Введите имя для AI" 
                               value="${{state.callData.aiName}}" 
                               onfocus="document.getElementById('aiName').previousElementSibling.classList.add('focused')"
                               onblur="if(!this.value) document.getElementById('aiName').previousElementSibling.classList.remove('focused')"
                               oninput="state.callData.aiName = this.value; validateForm();">
                    </div>
                    
                    <div class="input-group">
                        <label class="input-label ${{state.callData.callName ? 'focused' : ''}}" for="callName">Название звонка</label>
                        <input type="text" class="input-field" id="callName" placeholder="Введите название звонка" 
                               value="${{state.callData.callName}}"
                               onfocus="document.getElementById('callName').previousElementSibling.classList.add('focused')"
                               onblur="if(!this.value) document.getElementById('callName').previousElementSibling.classList.remove('focused')"
                               oninput="state.callData.callName = this.value; validateForm();">
                    </div>
                    
                    <div class="gender-container">
                        <label class="input-label">Пол модели</label>
                        <div class="gender-buttons">
                            <button class="gender-button male ${{state.callData.gender === 'male' ? '' : 'inactive'}}" 
                                    onclick="setGender('male')">
                                <img src="https://i.ibb.co/PX7Zh9H/male.png" alt="Male Icon" class="button-icon">
                                Мужской
                            </button>
                            <button class="gender-button female ${{state.callData.gender === 'female' ? '' : 'inactive'}}" 
                                    onclick="setGender('female')">
                                <img src="https://i.ibb.co/3m5DkhGX/female.png" alt="Female Icon" class="button-icon">
                                Женский
                            </button>
                        </div>
                    </div>
                    
                    <button class="call-button" id="callButton" onclick="startCall()" ${{state.callData.aiName && state.callData.callName ? '' : 'disabled'}}>
                        Позвонить
                    </button>
                </div>
            `;
            // Re-apply focus/blur listeners for labels
            document.getElementById('aiName').dispatchEvent(new Event('blur'));
            document.getElementById('callName').dispatchEvent(new Event('blur'));
            // Ensure typewriter effect is stopped on other pages
            if (typewriterInterval) {{
                clearInterval(typewriterInterval);
                typewriterInterval = null;
            }}
        }}
        
        function renderCallPage() {{
            app.innerHTML = `
                <div class="call-page page-transition">
                    <div class="call-header">
                        <div class="call-title">${{state.callData.callName}}</div>
                        <div class="call-time" id="callTimer">00:00</div>
                    </div>
                    
                    <div class="call-content">
                        <div class="call-avatars">
                            <div class="avatar-container">
                                <div class="avatar-border"></div>
                                <img src="${{state.userData.avatar}}" 
                                     class="avatar" 
                                     alt="Ваш аватар">
                                <div class="avatar-name">Вы</div>
                            </div>
                            
                            <div class="avatar-container">
                                <div class="avatar-border"></div>
                                <img src="https://i.ibb.co/gFHSmCNt/v.png" 
                                     class="avatar" 
                                     alt="Аватар AI">
                                <div class="avatar-name">${{state.callData.aiName}}</div>
                            </div>
                        </div>
                        
                        <div class="status-text" id="statusText">${{state.statusMessage || ''}}</div>

                        <div class="chat-wrapper">
                            <div class="chat-container" id="chatContainer">
                                <div class="chat-messages" id="chatMessages">
                                    <div class="empty-chat-message" id="emptyChatMessage">
                                        Начните общение с AI!
                                    </div>
                                    ${{state.messages.map(msg => `
                                        <div class="message ${{msg.sender === 'user' ? 'user-message' : 'ai-message'}}">
                                            ${{msg.text}}
                                            <div class="message-time">${{msg.time}}</div>
                                        </div>
                                    `).join('')}}
                                </div>
                            </div>
                            <div class="chat-input-container" id="chatInputContainer">
                                <input type="text" class="chat-input" id="chatInput" placeholder="Введите сообщение...">
                                <button class="send-button" onclick="sendTextMessage()">
                                    <img src="https://i.ibb.co/Xfcd77c8/send.png" alt="Send Icon" class="send-icon">
                                </button>
                            </div>
                        </div>
                        
                        <div class="call-controls">
                            <button class="control-button mic-toggle ${{state.isMuted ? 'inactive' : 'active'}}" id="muteButton" onclick="toggleMute()">
                                <img id="micIcon" class="control-icon" 
                                    src="${{state.isMuted ? 'https://i.ibb.co/RGF4zn4w/image.png' : 'https://i.ibb.co/1f2yTLPG/image.png'}}" 
                                    alt="Microphone Icon">
                            </button>
                            <button class="control-button end-call" onclick="endCall()">
                                <img src="https://i.ibb.co/xSfTW7Z4/image.png" alt="End Call Icon" class="control-icon black-fill">
                            </button>
                        </div>
                    </div>
                </div>
            `;
            
            // Scroll to bottom of chat
            const chatMessages = document.getElementById('chatMessages');
            if (chatMessages) {{
                chatMessages.scrollTop = chatMessages.scrollHeight;
            }}
            
            // Start call timer
            startCallTimer();
            
            // Check and hide/show empty chat message
            updateEmptyChatMessageVisibility();

            // Initialize call functionality if not already initialized for this callId
            if (state.callData.callId) {{
                fetchCallData(state.callData.callId).then(callData => {{
                    if (callData) {{
                        state.callData.aiName = callData.ai_name;
                        state.callData.callName = callData.call_name;
                        state.callData.gender = callData.gender;
                        state.messages = callData.messages || [];
                        // Если пользователь не аутентифицирован, фиксируем время начала звонка
                        if (!state.userData.isAuthenticated && !state.unregisteredCallStartTime) {{
                            state.unregisteredCallStartTime = new Date();
                        }}
                        initCall();
                        updateAvatars(); // Re-render avatars with correct names/gender
                        updateEmptyChatMessageVisibility();
                    }} else {{
                        // Call data not found, navigate to 404 page
                        navigateTo('notFound');
                    }}
                }});
            }} else {{
                // If no callId, go home (should not happen if navigated via /call/<id>)
                navigateTo('home');
            }}

            // Restore mute state
            updateMuteButtonDisplay();
            if (!state.isMuted) {{
                 startWebSpeechRecognition(); // Start microphone only if not muted
            }}
            // Ensure typewriter effect is stopped on other pages
            if (typewriterInterval) {{
                clearInterval(typewriterInterval);
                typewriterInterval = null;
            }}

            // Play expand sound cyclically
            stopExpandSound(); // Ensure it's stopped before starting a new one
            playExpandSound();
            state.expandSoundInterval = setInterval(playExpandSound, 1700); // Play every 1.7 seconds
        }}

        function renderNotFoundPage() {{
            app.innerHTML = `
                <div class="not-found-container page-transition">
                    <div class="not-found-title">404</div>
                    <div class="not-found-divider"></div>
                    <div class="not-found-text">такая страница не существует</div>
                    <button class="not-found-button" onclick="goHome()">на главную</button>
                </div>
            `;
            // Ensure typewriter effect is stopped on other pages
            if (typewriterInterval) {{
                clearInterval(typewriterInterval);
                typewriterInterval = null;
            }}
            // Ensure expand sound is stopped on 404 page
            stopExpandSound();
            playDeafenSound(); // Play deafen sound once
        }}
        
        // Form validation
        function validateForm() {{
            const aiName = document.getElementById('aiName');
            const callName = document.getElementById('callName');
            const callButton = document.getElementById('callButton');
            
            // Update state.callData directly from input values
            state.callData.aiName = aiName.value.trim();
            state.callData.callName = callName.value.trim();
            
            const isValid = state.callData.aiName.length > 0 && state.callData.callName.length > 0;
            
            callButton.disabled = !isValid;
            
            // Remove error classes if any
            if (aiName.classList.contains('error')) {{
                aiName.classList.remove('error');
            }}
            
            if (callName.classList.contains('error')) {{
                callName.classList.remove('error');
            }}
        }}
        
        // Set gender
        function setGender(gender) {{
            state.callData.gender = gender;
            // No need to re-render the entire page, just update the button classes
            const maleButton = document.querySelector('.gender-button.male');
            const femaleButton = document.querySelector('.gender-button.female');

            if (maleButton && femaleButton) {{
                if (gender === 'male') {{
                    maleButton.classList.remove('inactive');
                    femaleButton.classList.add('inactive');
                }} else {{
                    maleButton.classList.add('inactive');
                    femaleButton.classList.remove('inactive');
                }}
            }}
        }}

        function handleAuthButtonClick(event) {{
            // Prevent header onclick from triggering if this is the target
            event.stopPropagation(); 
            if (window.innerWidth <= 768) {{ // Mobile version
                state.mobileAuthButtonExpanded = !state.mobileAuthButtonExpanded;
                renderHomePage(); // Re-render to apply classes
            }} else {{ // Desktop version
                logout();
            }}
        }}
        
        // Start call
        async function startCall() {{
            const aiNameInput = document.getElementById('aiName');
            const callNameInput = document.getElementById('callName');
            const callButton = document.getElementById('callButton');
            
            if (state.callData.aiName.length === 0) {{
                aiNameInput.classList.add('error');
                return;
            }}
            
            if (state.callData.callName.length === 0) {{
                callNameInput.classList.add('error');
                return;
            }}
            
            // Проверка лимитов для незарегистрированных пользователей
            if (!state.userData.isAuthenticated) {{
                if (state.unregisteredCallStartTime && (new Date() - state.unregisteredCallStartTime) / 1000 >= 60) {{
                    showCustomModal("Время вышло", "Бесплатный звонок 1 минута. Войдите, чтобы продолжить.");
                    return;
                }}
            }} else if (state.userData.minutesBalance <= 0) {{
                 showCustomModal("Недостаточно минут", "У вас нет минут. Пополните баланс.");
                 return;
            }}

            // Generate unique call ID
            state.callData.callId = uuidv4();
            
            // Show loading spinner on button and disable
            callButton.innerHTML = `
                <div class="loading-spinner"></div>
                Позвонить
            `;
            callButton.disabled = true;
            
            // Save call data to the server immediately
            try {{
                const response = await fetch('/create_new_call', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                    }},
                    body: JSON.stringify({{
                        call_id: state.callData.callId,
                        ai_name: state.callData.aiName,
                        call_name: state.callData.callName,
                        gender: state.callData.gender,
                        user_id: state.userData.telegramId || 'anonymous' // Use telegramId if authenticated
                    }})
                }});
                const data = await response.json();
                if (data.success) {{
                    // No minute deduction here, it happens at the end of the call
                    // If unregistered, start tracking time
                    if (!state.userData.isAuthenticated && !state.unregisteredCallStartTime) {{
                        state.unregisteredCallStartTime = new Date();
                    }}
                    // Navigate to call page after 5 seconds to simulate connection
                    setTimeout(() => {{
                        navigateTo('call', state.callData.callId);
                    }}, 5000); // 5 seconds delay
                }} else {{
                    setStatusMessage('Ошибка создания звонка: ' + data.message);
                    callButton.innerHTML = 'Позвонить';
                    callButton.disabled = false;
                    showCustomModal("Ошибка", "Ошибка: " + data.message);
                }}
            }} catch (error) {{
                console.error('Error creating new call:', error);
                setStatusMessage('Ошибка сети.');
                callButton.innerHTML = 'Позвонить';
                callButton.disabled = false;
                showCustomModal("Ошибка", "Ошибка сети.");
            }}
        }}
        
        // Call timer
        function startCallTimer() {{
            if (state.callTimer) {{
                clearInterval(state.callTimer); // Clear existing timer to prevent duplicates
            }}
            state.callTime = 0;
            updateCallTimer();
            
            state.callTimer = setInterval(() => {{
                state.callTime++;
                updateCallTimer();

                // Проверка лимитов для незарегистрированных пользователей
                if (!state.userData.isAuthenticated && state.unregisteredCallStartTime) {{
                    const elapsedSeconds = (new Date() - state.unregisteredCallStartTime) / 1000;
                    if (elapsedSeconds >= 50 && !state.modalShown) {{ // Show warning 10 seconds before cutoff (at 50s)
                        showCustomModal("Время на исходе", "Бесплатный звонок скоро закончится.");
                        state.modalShown = true; // Set flag to prevent multiple popups
                    }}
                    if (elapsedSeconds >= 60) {{ // Cut off after 60 seconds
                        endCall();
                        showCustomModal("Время вышло", "Бесплатный звонок 1 минута. Войдите, чтобы продолжить.");
                        return;
                    }}
                }} else if (state.userData.isAuthenticated) {{
                     // Проверка баланса зарегистрированных пользователей
                    if (state.userData.minutesBalance > 0 && state.callTime >= (state.userData.minutesBalance * 60) - 10 && !state.modalShown) {{
                        showCustomModal("Минуты на исходе", `Осталось мало минут. Баланс: ${{formatMinutesDeclension(state.userData.minutesBalance)}}.`);
                        state.modalShown = true;
                    }} else if (state.callTime >= state.userData.minutesBalance * 60 && state.userData.minutesBalance > 0) {{ // Ensure it's not 0 already
                        endCall();
                        showCustomModal("Время вышло", "У вас закончились минуты. Пополните баланс.");
                        return;
                    }} else if (state.userData.minutesBalance === 0 && state.callTime > 0) {{
                        endCall();
                        showCustomModal("Время вышло", "У вас закончились минуты. Пополните баланс.");
                        return;
                    }}
                }}
            }}, 1000);
        }}
        
        function updateCallTimer() {{
            const minutes = Math.floor(state.callTime / 60).toString().padStart(2, '0');
            const seconds = (state.callTime % 60).toString().padStart(2, '0');
            
            const timerElement = document.getElementById('callTimer');
            if (timerElement) {{
                timerElement.textContent = `${{minutes}}:${{seconds}}`;
            }}
        }}
        
        // Call functionality
        function initCall() {{
            // Set up chat input
            const chatInput = document.getElementById('chatInput');
            if (chatInput) {{
                chatInput.addEventListener('keypress', (e) => {{
                    if (e.key === 'Enter') {{
                        sendTextMessage();
                    }}
                }});
            }}
            
            // Initial AI greeting if no messages yet
            if (state.messages.length === 0) {{
                setTimeout(() => {{
                    const greeting = `Привет! Я ${{state.callData.aiName}}. Чем могу помочь?`;
                    addAIMessage(greeting);
                    speakText(greeting);
                }}, 1500);
            }}

            // Restore mute state
            updateMuteButtonDisplay();
            if (!state.isMuted) {{
                 startWebSpeechRecognition(); // Start microphone only if not muted
            }}
        }}

        function startWebSpeechRecognition() {{
            // ONLY start if not muted, not processing AI response, and no AI audio is currently playing
            if (state.recognition && (state.recognition.recognizing !== true || state.recognition.readyState === 2) && !state.isProcessingAIResponse && !state.isMuted && (!state.currentAudio || state.currentAudio.paused)) {{
                try {{
                    state.recognition.start();
                    // Clear any previous timeout
                    clearTimeout(state.recognitionTimeout);
                    // Set a timeout to restart recognition if no speech is detected for a while
                    state.recognitionTimeout = setTimeout(() => {{
                        if (!state.isMuted) {{ // Only stop if microphone is still on
                            stopWebSpeechRecognition();
                        }}
                    }}, 5000); // Stop after 5 seconds of silence
                }} catch (e) {{
                    console.warn("Recognition already started or error:", e);
                }}
            }}
        }}

        function stopWebSpeechRecognition() {{
            if (state.recognition) {{
                state.recognition.stop();
                clearTimeout(state.recognitionTimeout);
            }}
        }}
        
        async function processUserInput(text) {{
            state.isProcessingAIResponse = true;
            setStatusMessage('Генерирую ответ...');
            state.aiSpeaking = false;
            updateAvatars();
            stopWebSpeechRecognition(); // Stop recognition while AI processes
            
            try {{
                // Add retry logic for mobile
                let attempts = 0;
                let response;
                
                while (attempts < 3) {{
                    try {{
                        response = await fetch('/generate_ai_response', {{
                            method: 'POST',
                            headers: {{
                                'Content-Type': 'application/json',
                            }},
                            body: JSON.stringify({{
                                prompt: text,
                                call_id: state.callData.callId,
                                user_id: state.userData.telegramId || 'anonymous',
                                ai_name: state.callData.aiName
                            }})
                        }});
                        
                        if (response.ok) break;
                        
                    }} catch (e) {{
                        console.log(`Attempt ${{attempts + 1}} failed`, e);
                    }}
                    
                    attempts++;
                    if (attempts < 3) {{
                        await new Promise(resolve => setTimeout(resolve, 1000 * attempts));
                    }}
                }}
                
                if (!response.ok) throw new Error('Failed after retries');
                
                const data = await response.json();
                
                if (data.success && data.response_text) {{
                    addAIMessage(data.response_text);
                    speakText(data.response_text);
                }} else {{
                    console.error('AI response generation failed:', data.message);
                    setStatusMessage('Ошибка генерации AI.');
                    state.aiSpeaking = false;
                    state.isProcessingAIResponse = false;
                    updateAvatars();
                    setTimeout(() => setStatusMessage(''), 2000);
                    if (!state.isMuted) {{
                        startWebSpeechRecognition();
                    }}
                }}
            }} catch (error) {{
                console.error('Ошибка при запросе к AI:', error);
                setStatusMessage('Ошибка сети AI.');
                state.aiSpeaking = false;
                state.isProcessingAIResponse = false;
                updateAvatars();
                setTimeout(() => setStatusMessage(''), 2000);
                if (!state.isMuted) {{
                    startWebSpeechRecognition();
                }}
            }}
        }}
        
        async function speakText(text) {{
            setStatusMessage('Озвучивание...');
            state.aiSpeaking = true;
            state.isProcessingAIResponse = true; // Still processing until speech finishes
            updateAvatars();
            stopWebSpeechRecognition(); // Stop recognition while AI speaks
            
            try {{
                const response = await fetch('/synthesize_speech', {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                    }},
                    body: JSON.stringify({{
                        text: text,
                        gender: state.callData.gender // Pass gender to backend
                    }})
                }});
                
                if (!response.ok) {{
                    throw new Error(`HTTP error! status: ${{response.status}}`);
                }}
                
                const audioBlob = await response.blob();
                const audioUrl = URL.createObjectURL(audioBlob);
                
                if (state.currentAudio) {{
                    state.currentAudio.pause();
                    state.currentAudio.src = '';
                }}
                
                state.currentAudio = new Audio(audioUrl);
                state.currentAudio.play();
                
                state.currentAudio.onended = () => {{
                    state.aiSpeaking = false;
                    state.isProcessingAIResponse = false;
                    updateAvatars();
                    setStatusMessage('');
                    URL.revokeObjectURL(audioUrl); // Clean up blob URL
                    if (!state.isMuted && state.currentPage === 'call') {{
                        startWebSpeechRecognition(); // Restart recognition after AI finishes speaking
                    }}
                }};
                
                state.currentAudio.onerror = (e) => {{
                    console.error('Audio playback error:', e);
                    setStatusMessage('Общайтесь и наслаждайтесь!');
                    state.aiSpeaking = false;
                    state.isProcessingAIResponse = false;
                    updateAvatars();
                    setTimeout(() => setStatusMessage(''), 3000);
                    URL.revokeObjectURL(audioUrl); // Clean up blob URL
                    if (!state.isMuted && state.currentPage === 'call') {{
                        startWebSpeechRecognition(); // Attempt to restart recognition even on error
                    }}
                }};

            }} catch (error) {{
                console.error('Ошибка синтеза речи:', error);
                setStatusMessage('Ошибка синтеза речи.');
                state.aiSpeaking = false;
                state.isProcessingAIResponse = false;
                updateAvatars();
                setTimeout(() => setStatusMessage(''), 3000);
                if (!state.isMuted && state.currentPage === 'call') {{
                    startWebSpeechRecognition(); // Attempt to restart recognition even on error
                }}
            }}
        }}
        
        function addUserMessage(text) {{
            const message = {{
                sender: 'user',
                text: text,
                time: getCurrentTime()
            }};
            state.messages.push(message);
            // Save updated call data to server
            updateCallMessages(state.callData.callId, state.messages);
            renderMessage(message);
            state.userSpeaking = false; // Reset user speaking state immediately after message is added
            updateAvatars();
            updateEmptyChatMessageVisibility(); // Check and hide empty chat message
        }}
        
        function addAIMessage(text) {{
            const message = {{
                sender: 'ai',
                text: text,
                time: getCurrentTime()
            }};
            state.messages.push(message);
            // Save updated call data to server
            updateCallMessages(state.callData.callId, state.messages);
            renderMessage(message);
            updateEmptyChatMessageVisibility(); // Check and hide empty chat message
        }}
        
        function renderMessage(message) {{
            const chatMessages = document.getElementById('chatMessages');
            if (chatMessages) {{
                const messageElement = document.createElement('div');
                messageElement.className = `message ${{message.sender === 'user' ? 'user-message' : 'ai-message'}}`;
                messageElement.innerHTML = `
                    ${{message.text}}
                    <div class="message-time">${{message.time}}</div>
                `;
                chatMessages.appendChild(messageElement);
                chatMessages.scrollTop = chatMessages.scrollHeight;
            }}
        }}
        
        function updateEmptyChatMessageVisibility() {{
            const emptyMessageElement = document.getElementById('emptyChatMessage');
            if (emptyMessageElement) {{
                if (state.messages.length === 0) {{
                    emptyMessageElement.style.display = 'block';
                }} else {{
                    emptyMessageElement.style.display = 'none';
                }}
            }}
        }}

        function getCurrentTime() {{
            const now = new Date();
            return now.getHours().toString().padStart(2, '0') + ':' + 
                   now.getMinutes().toString().padStart(2, '0');
        }}
        
        function setStatusMessage(message) {{
            state.statusMessage = message;
            const statusElement = document.getElementById('statusText');
            if (statusElement) {{
                statusElement.textContent = message;
            }}
        }}
        
        function updateAvatars() {{
            const userAvatarContainer = document.querySelector('.call-avatars .avatar-container:first-child');
            const aiAvatarContainer = document.querySelector('.call-avatars .avatar-container:last-child');

            if (userAvatarContainer && aiAvatarContainer) {{
                userAvatarContainer.classList.toggle('speaking', state.userSpeaking);
                aiAvatarContainer.classList.toggle('speaking', state.aiSpeaking);
            }}
        }}
        
        function toggleMute() {{
            state.isMuted = !state.isMuted;
            updateMuteButtonDisplay();
            
            if (state.isMuted) {{
                stopWebSpeechRecognition();
                // Optionally stop AI speaking if muted and not actively speaking
                if (state.currentAudio && !state.currentAudio.paused) {{
                    state.currentAudio.pause();
                    state.aiSpeaking = false;
                    state.isProcessingAIResponse = false;
                    updateAvatars();
                }}
                setStatusMessage(''); // Clear status when microphone is off
            }} else {{
                // If unmuting, and AI is not speaking and not processing a response, start recognition
                if (!state.isProcessingAIResponse && state.currentPage === 'call' && (!state.currentAudio || state.currentAudio.paused)) {{
                    startWebSpeechRecognition();
                }}
            }}
        }}

        function updateMuteButtonDisplay() {{
            const muteButton = document.getElementById('muteButton');
            const micIcon = document.getElementById('micIcon');
            if (muteButton && micIcon) {{
                muteButton.classList.toggle('active', !state.isMuted);
                micIcon.src = state.isMuted ? 'https://i.ibb.co/RGF4zn4w/image.png' : 'https://i.ibb.co/1f2yTLPG/image.png';
                if ('vibrate' in navigator) {{
                    navigator.vibrate(50); // Short vibration
                }}
            }}
        }}
        
        function sendTextMessage() {{
            const chatInput = document.getElementById('chatInput');
            if (chatInput && chatInput.value.trim()) {{
                const text = chatInput.value.trim();
                addUserMessage(text);
                chatInput.value = '';
                processUserInput(text);
            }}
        }}
        
        async function endCall() {{
            // Stop call timer
            if (state.callTimer) {{
                clearInterval(state.callTimer);
                state.callTimer = null;
            }}
            
            // Stop microphone/speech recognition
            stopWebSpeechRecognition();
            
            // Stop any current audio playback
            if (state.currentAudio) {{
                state.currentAudio.pause();
                state.currentAudio.src = '';
                state.currentAudio = null;
            }}

            // Play deafen sound once and stop expand sound
            stopExpandSound();
            playDeafenSound();

            // Send beacon to server to end and delete the call
            // This will handle minute deduction and call deletion on the server side
            if (state.callData.callId) {{
                const payload = JSON.stringify({{
                    elapsed_seconds: state.callTime
                }});
                navigator.sendBeacon(`/end_and_delete_call/${{state.callData.callId}}`, new Blob([payload], {{type : 'application/json'}}));
            }}
            
            // Clear current call data (client-side)
            state.callData.aiName = '';
            state.callData.callName = '';
            state.callData.gender = 'male';
            state.callData.callId = null;
            state.messages = [];
            state.unregisteredCallStartTime = null; // Reset for unregistered users
            state.modalShown = false; // Reset modal flag

            // Immediately go to home page
            navigateTo('home');
            
            // Show feedback modal after a short delay, but only if no other modal is active
            if (!document.querySelector('.modal-overlay')) {{
                setTimeout(showFeedbackModal, 500);
            }}
        }}
        
        async function fetchCallData(callId) {{
            try {{
                const response = await fetch(`/get_call_data/${{callId}}`);
                const data = await response.json();
                if (data.success) {{
                    return data.call_data;
                }}
            }} catch (error) {{
                console.error('Error fetching call data:', error);
            }}
            return null;
        }}

        async function updateCallMessages(callId, messages) {{
            try {{
                await fetch(`/update_call_messages/${{callId}}`, {{
                    method: 'POST',
                    headers: {{
                        'Content-Type': 'application/json',
                    }},
                    body: JSON.stringify({{ messages: messages }})
                }});
            }} catch (error) {{
                console.error('Error updating call messages:', error);
            }}
        }}

        function showCustomModal(title, message) {{
            const existingModal = document.querySelector('.modal-overlay');
            if (existingModal) {{
                // If a modal is already open, don't open another one
                return;
            }}

            const modal = document.createElement('div');
            modal.className = 'modal-overlay';
            modal.innerHTML = `
                <div class="modal-content">
                    <div class="modal-close" onclick="closeCustomModal()"></div>
                    <h2 class="modal-title">${{title}}</h2>
                    <p>${{message}}</p>
                </div>
            `;
            
            modal.addEventListener('click', (e) => {{
                if (e.target === modal) {{
                    closeCustomModal();
                }}
            }});

            document.body.appendChild(modal);
            setTimeout(() => modal.classList.add('show'), 10); // Show with animation
            state.modalShown = true;
        }}

        function closeCustomModal() {{
            const modal = document.querySelector('.modal-overlay');
            if (modal) {{
                modal.classList.remove('show');
                modal.addEventListener('transitionend', () => modal.remove(), {{ once: true }});
            }}
            state.modalShown = false; // Reset modal flag when closed
        }}

        function showFeedbackModal() {{
            const modal = document.createElement('div');
            modal.className = 'modal-overlay';
            modal.innerHTML = `
                <div class="modal-content" id="feedbackModalContent">
                    <div class="modal-close" onclick="closeFeedbackModal()"></div>
                    <h2 class="modal-title">Как вам звонок с AI?</h2>
                    
                    ${{state.feedbackSubmitted ? `
                        <p class="thank-you-message">Спасибо за ваш отзыв!</p>
                    ` : `
                        <textarea class="feedback-input" id="feedbackText" placeholder="Напишите ваш отзыв здесь..."></textarea>
                        <button class="feedback-submit" onclick="submitFeedback()">Отправить</button>
                    `}}
                </div>
            `;
            
            // Close modal when clicking outside
            modal.addEventListener('click', (e) => {{
                if (e.target === modal) {{
                    closeFeedbackModal();
                }}
            }});
            
            document.body.appendChild(modal);
            setTimeout(() => modal.classList.add('show'), 10); // Show with animation
        }}
        
        function closeFeedbackModal() {{
            const modal = document.querySelector('.modal-overlay');
            if (modal) {{
                modal.classList.remove('show');
                modal.addEventListener('transitionend', () => modal.remove(), {{ once: true }});
            }}
        }}
        
        async function submitFeedback() {{
            const feedbackText = document.getElementById('feedbackText').value.trim();
            
            if (feedbackText.length > 0) {{
                try {{
                    const response = await fetch('/submit_feedback', {{
                        method: 'POST',
                        headers: {{
                            'Content-Type': 'application/json',
                        }},
                        body: JSON.stringify({{ feedback: feedbackText }})
                    }});
                    const data = await response.json();
                    if (data.success) {{
                        const feedbackModalContent = document.getElementById('feedbackModalContent');
                        if (feedbackModalContent) {{
                            // Smoothly replace content with thank you message
                            feedbackModalContent.style.opacity = '0';
                            feedbackModalContent.style.transform = 'translateY(10px)';
                            setTimeout(() => {{
                                feedbackModalContent.innerHTML = `
                                    <div class="modal-close" onclick="closeFeedbackModal()"></div>
                                    <h2 class="modal-title">Отзыв отправлен!</h2>
                                    <p class="thank-you-message">Спасибо за ваш отзыв!</p>
                                `;
                                feedbackModalContent.style.opacity = '1';
                                feedbackModalContent.style.transform = 'translateY(0)';
                            }}, 300); // Wait for fade-out to complete

                            setTimeout(() => {{
                                closeFeedbackModal();
                            }}, 2000); // Close entirely after 2 seconds
                        }}
                    }} else {{
                        console.error('Feedback submission failed:', data.message);
                        setStatusMessage('Ошибка отправки отзыва.');
                    }}
                }} catch (error) {{
                    console.error('Error submitting feedback:', error);
                    setStatusMessage('Ошибка сети при отправке отзыва.');
                }}
            }}
        }}
        
        function showTelegramAuth() {{
            const modal = document.createElement('div');
            modal.className = 'modal-overlay';
            modal.innerHTML = `
                <div class="modal-content telegram-modal">
                    <div class="modal-close" onclick="closeFeedbackModal()"></div>
                    <h2 class="modal-title">Вход через Telegram</h2>
                    
                    <svg class="telegram-logo" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M12 2C6.48 2 2 6.48 2 12C2 17.52 6.48 22 12 22C17.52 22 22 17.52 22 12C22 6.48 17.52 2 12 2ZM16.64 8.8C16.49 10.38 15.84 14.22 15.51 15.99C15.37 16.74 15.09 16.99 14.83 17.02C14.25 17.07 13.81 16.64 13.25 16.27C12.37 15.69 11.87 15.33 11.02 14.77C10.03 14.12 10.67 13.76 11.24 13.18C11.39 13.03 13.95 10.7 14 10.49C14.0069 10.4582 14.006 10.4252 13.9973 10.3938C13.9886 10.3624 13.9724 10.3337 13.95 10.31C13.89 10.26 13.81 10.28 13.74 10.29C13.65 10.31 12.25 11.24 9.52 13.08C9.12 13.35 8.76 13.49 8.44 13.48C8.08 13.47 7.4 13.28 6.89 13.11C6.26 12.91 5.77 12.8 5.81 12.45C5.83 12.27 6.08 12.09 6.55 11.9C9.47 10.63 11.41 9.79 12.38 9.39C15.16 8.23 15.73 8.03 16.11 8.03C16.19 8.03 16.38 8.05 16.5 8.15C16.6 8.23 16.63 8.34 16.64 8.42C16.63 8.48 16.65 8.66 16.64 8.8Z" fill="#0088cc"/>
                    </svg>
                    
                    <p>Для входа в аккаунт нажмите кнопку ниже и авторизуйтесь через Telegram</p>
                    
                    <a href="#" class="telegram-button" target="_blank" id="telegramAuthLink">
                        <svg class="telegram-icon" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <path d="M12 2C6.48 2 2 6.48 2 12C2 17.52 6.48 22 12 22C17.52 22 22 17.52 22 12C22 6.48 17.52 2 12 2ZM16.64 8.8C16.49 10.38 15.84 14.22 15.51 15.99C15.37 16.74 15.09 16.99 14.83 17.02C14.25 17.07 13.81 16.64 13.25 16.27C12.37 15.69 11.87 15.33 11.02 14.77C10.03 14.12 10.67 13.76 11.24 13.18C11.39 13.03 13.95 10.7 14 10.49C14.0069 10.4582 14.006 10.4252 13.9973 10.3938C13.9886 10.3624 13.9724 10.3337 13.95 10.31C13.89 10.26 13.81 10.28 13.74 10.29C13.65 10.31 12.25 11.24 9.52 13.08C9.12 13.35 8.76 13.49 8.44 13.48C8.08 13.47 7.4 13.28 6.89 13.11C6.26 12.91 5.77 12.8 5.81 12.45C5.83 12.27 6.08 12.09 6.55 11.9C9.47 10.63 11.41 9.79 12.38 9.39C15.16 8.23 15.73 8.03 16.11 8.03C16.19 8.03 16.38 8.05 16.5 8.15C16.6 8.23 16.63 8.34 16.64 8.42C16.63 8.48 16.65 8.66 16.64 8.8Z" fill="white"/>
                        </svg>
                        Войти через Telegram
                    </a>
                </div>
            `;
            
            // Close modal when clicking outside
            modal.addEventListener('click', (e) => {{
                if (e.target === modal) {{
                    closeFeedbackModal();
                }}
            }});

            // Set the login URL dynamically after the modal is appended
            // This URL will be replaced by the backend via the /generate_auth_link endpoint
            fetch('/generate_auth_link')
                .then(response => response.json())
                .then(data => {{
                    const telegramAuthLink = modal.querySelector('#telegramAuthLink');
                    if (telegramAuthLink && data.auth_link) {{
                        telegramAuthLink.href = data.auth_link;
                    }}
                }})
                .catch(error => console.error('Error generating auth link:', error));

            document.body.appendChild(modal);
            setTimeout(() => modal.classList.add('show'), 10); // Show with animation
        }}
        
        function showUserMenu() {{
            // For now, only logout option:
            logout(); 
        }}

        function logout() {{
            localStorage.removeItem('authToken');
            state.userData = {{
                isAuthenticated: false,
                name: 'Гость',
                avatar: '{DEFAULT_AVATAR_URL}',
                telegramId: null,
                minutesBalance: 0
            }};
            goHome();
        }}
        
        function uuidv4() {{
            return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {{
                const r = Math.random() * 16 | 0, v = c === 'x' ? r : (r & 0x3 | 0x8);
                return v.toString(16);
            }});
        }}
        
        // Initialize the app when the page loads
        window.onload = init;
    </script>
</body>
</html>
"""

@app.before_request
def before_request():
    """Загружает данные пользователей, звонков и токенов перед каждым запросом."""
    # Загружаем active_calls
    try:
        with open(CALLS_DB, 'rb') as f:
            current_calls = pickle.load(f)
            active_calls.update(current_calls) # Обновляем глобальные active_calls
    except (EOFError, FileNotFoundError):
        pass # Будет пусто или инициализировано при запуске

    # Загружаем users_data
    try:
        with open(USERS_DB, 'rb') as f:
            current_users = pickle.load(f)
            users_data.update(current_users) # Обновляем глобальные users_data
    except (EOFError, FileNotFoundError):
        pass

    # Загружаем auth_tokens_map
    try:
        with open(AUTH_TOKENS_DB, 'rb') as f:
            current_auth_tokens = pickle.load(f)
            # Очищаем просроченные токены
            for token, data in list(current_auth_tokens.items()):
                if isinstance(data, dict) and 'expiration_time' in data:
                    try:
                        if datetime.now() > datetime.fromisoformat(data['expiration_time']):
                            del current_auth_tokens[token]
                    except ValueError: # Если формат даты неправильный
                        del current_auth_tokens[token] # Удаляем некорректный токен
            auth_tokens_map.update(current_auth_tokens)
    except (EOFError, FileNotFoundError):
        pass

def save_auth_tokens():
    """Сохраняет карту токенов авторизации на диск."""
    with open(AUTH_TOKENS_DB, 'wb') as f:
        pickle.dump(auth_tokens_map, f)

@app.route('/')
def home():
    return HTML_TEMPLATE

@app.route('/create-call')
def create_call():
    return HTML_TEMPLATE

@app.route('/call/<call_id>')
def call(call_id):
    """Отображает страницу звонка для данного call_id."""
    # Проверяем существование звонка с дополнительной обработкой ошибок
    try:
        # Загружаем актуальные данные из файла
        with open(CALLS_DB, 'rb') as f:
            current_calls = pickle.load(f)
            
        if call_id not in current_calls:
            # Дополнительная проверка - возможно call_id в памяти, но не в файле
            if call_id in active_calls:
                return HTML_TEMPLATE
            print(f"Звонок не найден: {call_id}")
            return redirect(url_for('not_found_page'))
        
        # Обновляем active_calls на случай, если они устарели
        active_calls.update(current_calls)
        return HTML_TEMPLATE
        
    except Exception as e:
        print(f"Ошибка загрузки данных звонка: {str(e)}")
        # Проверяем, есть ли call_id в памяти (на случай проблем с файлом)
        if call_id in active_calls:
            return HTML_TEMPLATE
        return redirect(url_for('not_found_page'))

@app.route('/generate_auth_link', methods=['GET'])
def generate_auth_link():
    """Генерирует ссылку для авторизации через Telegram бота."""
    short_auth_key = secrets.token_urlsafe(16)
    auth_tokens_map[short_auth_key] = {
        'user_id': None, # user_id будет установлен после авторизации в боте
        'expiration_time': (datetime.now() + timedelta(hours=1)).isoformat()
    }
    save_auth_tokens() # Сохраняем обновленный auth_tokens_map
    auth_link = f"https://t.me/GPTzov_bot?start={short_auth_key}"
    return jsonify({'auth_link': auth_link})

@app.route('/check-auth', methods=['POST'])
def check_auth():
    """Проверяет токен авторизации и возвращает данные пользователя."""
    token = request.json.get('token')
    
    if not token:
        return jsonify({'authenticated': False})
    
    auth_data = auth_tokens_map.get(token)
    
    # Проверяем токен и его срок действия
    if auth_data and isinstance(auth_data, dict) and 'user_id' in auth_data and 'expiration_time' in auth_data:
        user_id = auth_data['user_id']
        expiration_str = auth_data['expiration_time']
        
        try:
            expiration = datetime.fromisoformat(expiration_str)
            if datetime.now() > expiration:
                # Токен просрочен, удаляем
                auth_tokens_map.pop(token, None)
                save_auth_tokens()
                return jsonify({'authenticated': False})
        except ValueError: # Если формат даты неправильный
            auth_tokens_map.pop(token, None)
            save_auth_tokens()
            return jsonify({'authenticated': False})

        # Важно: user_id в users_data хранится как int, поэтому преобразуем
        user_id_int = int(user_id) if user_id is not None else None

        if user_id_int in users_data: 
            user = users_data[user_id_int]
            return jsonify({
                'authenticated': True,
                'user': {
                    'name': user.get('first_name', f"Пользователь {user_id_int}"),
                    'avatar': user.get('avatar', DEFAULT_AVATAR_URL), # Обновленный дефолтный аватар
                    'telegramId': user['id'],
                    'minutes_balance': user.get('minutes_balance', 0)
                }
            })
    
    return jsonify({'authenticated': False})

@app.route('/telegram-auth-callback')
def telegram_auth_callback():
    """Обратный вызов для Telegram авторизации."""
    token = request.args.get('token')
    
    response = make_response(render_template_string("""
        <!DOCTYPE html>
        <html>
        <head>
            <script>
                // Передаем токен в localStorage
                localStorage.setItem('authToken', '{{ token }}');
                localStorage.removeItem('authError'); // Очищаем возможные ошибки
                // Перенаправляем на главную страницу, где JS инициализирует авторизацию
                window.location.href = '/'; 
            </script>
        </head>
        <body>
            <p>Авторизация завершена. Перенаправление...</p>
        </body>
        </html>
    """, token=token))
    
    # Устанавливаем безопасные куки (не обязательно, но хорошая практика)
    response.set_cookie(
        'auth_token', 
        token, # Используем тот же токен, что и в localStorage
        max_age=AUTH_TOKEN_EXPIRE_HOURS*3600,
        httponly=True, 
        secure=True,
        samesite='Lax'
    )
    
    return response


@app.route('/create_new_call', methods=['POST'])
def create_new_call():
    """Создает новый звонок с AI."""
    try:
        data = request.json
        call_id = data.get('call_id')
        ai_name = data.get('ai_name')
        call_name = data.get('call_name')
        gender = data.get('gender')
        raw_user_id = data.get('user_id') # Получаем user_id как строку или 'anonymous'

        if not all([call_id, ai_name, call_name, gender]):
            return jsonify({
                'success': False, 
                'message': 'Недостаточно данных.'
            }), 400

        user_id = None
        if raw_user_id != 'anonymous':
            try:
                user_id = int(raw_user_id) # Преобразуем в int для поиска в users_data
            except ValueError:
                return jsonify({
                    'success': False,
                    'message': 'Некорректный формат ID пользователя.'
                }), 400
        
        # Проверка лимитов для незарегистрированных пользователей
        if user_id is None: # Это анонимный пользователь
            client_ip = request.remote_addr
            # Для анонимных пользователей просто разрешаем создание звонка,
            # лимит времени будет контролироваться на фронтенде.
            # Если бы мы хотели строгий лимит по IP, логика была бы здесь.
            pass # Удаляем старую логику проверки IP и блокировки
        elif user_id in users_data: # Проверяем баланс для зарегистрированных (ключ в users_data - int)
            user_balance = users_data[user_id].get('minutes_balance', 0)
            if user_balance <= 0:
                return jsonify({
                    'success': False,
                    'message': 'Недостаточно минут.'
                }), 403
            # Здесь нет уменьшения баланса, это будет сделано после окончания звонка
        else: # Если user_id не анонимный, но не найден в базе данных
             return jsonify({
                'success': False,
                'message': 'Пользователь не найден.'
            }), 400

        # Создаем запись о звонке
        call_data = {
            'ai_name': ai_name[:50],  # Ограничиваем длину имени
            'call_name': call_name[:100],
            'gender': gender if gender in ['male', 'female'] else 'male',
            'messages': [],
            'user_id': user_id, # Сохраняем user_id как int или None для анонимного
            'created_at': datetime.now().isoformat(),
            'last_active': datetime.now().isoformat()
        }

        # Атомарно обновляем данные
        with open(CALLS_DB, 'rb+') as f:
            try:
                current_calls = pickle.load(f)
            except EOFError:
                current_calls = {}
                
            current_calls[call_id] = call_data
            f.seek(0)
            pickle.dump(current_calls, f)
            active_calls[call_id] = call_data # Обновляем активные звонки в памяти

        return jsonify({
            'success': True, 
            'call_id': call_id,
            'call_link': f"/call/{call_id}"  # Возвращаем полную ссылку
        })
        
    except Exception as e:
        print(f"Ошибка в create_new_call: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Внутренняя ошибка сервера.'
        }), 500

@app.route('/get_call_data/<call_id>', methods=['GET'])
def get_call_data(call_id):
    """Получает данные звонка по его ID."""
    call_data = active_calls.get(call_id)
    if call_data:
        return jsonify({'success': True, 'call_data': call_data})
    return jsonify({'success': False, 'message': 'Звонок не найден.'}), 404

@app.route('/update_call_messages/<call_id>', methods=['POST'])
def update_call_messages(call_id):
    """Обновляет сообщения для указанного звонка."""
    messages = request.json.get('messages')
    if call_id in active_calls:
        active_calls[call_id]['messages'] = messages
        try:
            with open(CALLS_DB, 'wb') as f:
                pickle.dump(active_calls, f)
        except Exception as e:
            print(f"Ошибка сохранения calls_db: {e}")
            return jsonify({'success': False, 'message': 'Не удалось обновить сообщения.'}), 500
        return jsonify({'success': True})
    else:
      return jsonify({'success': False, 'message': 'Звонок не найден.'}), 404

@app.route('/end_and_delete_call/<call_id>', methods=['POST'])
def end_and_delete_call(call_id):
    """
    Завершает звонок, списывает минуты (если пользователь авторизован)
    и удаляет звонок из базы данных.
    """
    data = request.json
    elapsed_seconds = data.get('elapsed_seconds', 0) # Default to 0 if not provided

    try:
        # Load current calls data
        with open(CALLS_DB, 'rb') as f:
            current_calls = pickle.load(f)

        call_data = current_calls.get(call_id)
        if not call_data:
            print(f"Попытка завершить и удалить несуществующий звонок: {call_id}")
            return jsonify({'success': False, 'message': 'Звонок не найден.'}), 404

        user_id = call_data.get('user_id')

        # Deduct minutes if authenticated
        if user_id is not None and user_id != 'anonymous':
            try:
                user_id_int = int(user_id)
                # Load users data
                with open(USERS_DB, 'rb') as f_users:
                    current_users_data = pickle.load(f_users)

                if user_id_int in current_users_data:
                    minutes_to_deduct = math.ceil(elapsed_seconds / 60)
                    current_balance = current_users_data[user_id_int].get('minutes_balance', 0)
                    new_balance = max(0, current_balance - minutes_to_deduct)
                    current_users_data[user_id_int]['minutes_balance'] = new_balance

                    with open(USERS_DB, 'wb') as f_users:
                        pickle.dump(current_users_data, f_users)
                    print(f"Минуты списаны для пользователя {user_id_int}: {current_balance} -> {new_balance}")
                else:
                    print(f"Пользователь {user_id_int} не найден для списания минут.")
            except Exception as e:
                print(f"Ошибка при списании минут для звонка {call_id}: {e}")

        # Remove the call from active_calls and save to file
        if call_id in current_calls:
            del current_calls[call_id]
            # Also remove from in-memory active_calls for immediate effect
            if call_id in active_calls:
                del active_calls[call_id]
        
        with open(CALLS_DB, 'wb') as f:
            pickle.dump(current_calls, f)
        
        print(f"Звонок {call_id} завершен и удален.")
        return jsonify({'success': True})

    except Exception as e:
        print(f"Критическая ошибка при завершении и удалении звонка {call_id}: {e}")
        return jsonify({'success': False, 'message': f'Внутренняя ошибка сервера: {e}'}), 500

@app.route('/recognize_speech', methods=['POST'])
def recognize_speech():
    """Распознает речь из аудиоданных."""
    if 'audio_data' not in request.files:
        return jsonify({'success': False, 'message': 'Аудио данные не предоставлены.'}), 400

    audio_file = request.files['audio_data']
    audio_buffer = io.BytesIO(audio_file.read())

    try:
        audio = AudioSegment.from_file(audio_buffer, format="wav")
        wav_buffer = io.BytesIO()
        audio.export(wav_buffer, format="wav")
        wav_buffer.seek(0)
    except Exception as e:
        print(f"Ошибка конвертации аудио: {e}")
        return jsonify({'success': False, 'message': f'Ошибка конвертации аудио: {e}'}), 400

    r = sr.Recognizer()
    try:
        with sr.AudioFile(wav_buffer) as source:
            audio_data = r.record(source)
            text = r.recognize_google(audio_data, language="ru-RU")
            return jsonify({'success': True, 'text': text})
    except sr.UnknownValueError:
        return jsonify({'success': False, 'message': 'Не удалось распознать аудио.'})
    except sr.RequestError as e:
        return jsonify({'success': False, 'message': f'Ошибка сервиса распознавания речи: {e}'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'Неожиданная ошибка: {e}'})

@app.route('/generate_ai_response', methods=['POST'])
def generate_ai_response():
    """Генерирует ответ AI на основе промпта и истории звонка."""
    data = request.json
    prompt = data.get('prompt')
    call_id = data.get('call_id')
    ai_name = data.get('ai_name')
    user_id = data.get('user_id', 'anonymous')  # Получаем user_id с дефолтом
    
    if not prompt:
        return jsonify({'success': False, 'message': 'Промпт не предоставлен.'}), 400
    
    # Загружаем данные звонков из файла, чтобы получить актуальные
    try:
        with open(CALLS_DB, 'rb') as f:
            current_calls = pickle.load(f)
    except (EOFError, FileNotFoundError):
        current_calls = {}
    
    # Если звонок не найден, пытаемся восстановить его из active_calls или создать новый
    if call_id not in current_calls:
        if call_id in active_calls:
            current_calls[call_id] = active_calls[call_id]
        else:
            # Создаем минимальную запись о звонке, если не существует (резерв для мобильных)
            current_calls[call_id] = {
                'ai_name': ai_name or 'AI Помощник',
                'call_name': 'Мобильный звонок',
                'gender': 'male',
                'messages': [],
                'user_id': user_id, # Сохраняем user_id как строку или None для анонимного
                'created_at': datetime.now().isoformat(),
                'last_active': datetime.now().isoformat()
            }
            active_calls[call_id] = current_calls[call_id]
            with open(CALLS_DB, 'wb') as f:
                pickle.dump(current_calls, f)
    
    # Теперь продолжаем генерацию, используя гарантированные данные звонка
    def try_generate_with_token(token_key):
        try:
            genai.configure(api_key=GEMINI_API_TOKENS[token_key])
            current_model = genai.GenerativeModel('gemini-2.0-flash')
            
            # Подготавливаем историю чата
            chat_history = []
            ai_role_instruction = (
                f"Ты - {current_calls[call_id]['ai_name']}. Ты должен вести диалог от имени этого персонажа, "
                f"быть этим персонажем по эмоциям, манере общения и тд, но при этом ты должен остаться "
                f"функциональным ИИ, также не используй в ответе эмодзи, любые знаки препинания и другие символы, "
                f"отгораживай участки в которых должна быть длинная пауза одной точкой на конце предложения. "
                f"Отвечай кратко, понятно, как будто твой текст - это текст из разговора по телефону. Также не отвечай прям слишком коротко"
            )
            chat_history.append({"role": "user", "parts": [{"text": ai_role_instruction}]})

            # Получаем последние 5 сообщений для контекста
            for msg in current_calls[call_id]['messages'][-5:]:
                role = "user" if msg['sender'] == 'user' else "model"
                # Очищаем текст от лишних символов
                clean_text = ''.join(c for c in msg['text'] if c.isalnum() or c.isspace() or c in '.,!?-:;"\'')
                chat_history.append({"role": role, "parts": [{"text": clean_text}]})
            
            # Добавляем текущий промпт
            clean_prompt = ''.join(c for c in prompt if c.isalnum() or c.isspace() or c in '.,!?-:;"\'')
            chat_history.append({"role": "user", "parts": [{"text": clean_prompt}]})

            # Генерируем ответ с таймаутом
            response = current_model.generate_content(
                chat_history,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=500,
                    temperature=0.7
                ),
                request_options={'timeout': 10}
            )
            
            if not response.text:
                raise ValueError("Пустой ответ от AI")
                
            # Очищаем ответ
            ai_response_text = ''.join(
                c for c in response.text 
                if c.isalnum() or c.isspace() or c in '.,!?-:;"\''
            ).strip()
            
            # Обновляем сообщения звонка
            current_calls[call_id]['messages'].append({
                'sender': 'ai',
                'text': ai_response_text[:500],
                'time': datetime.now().strftime('%H:%M')
            })
            current_calls[call_id]['last_active'] = datetime.now().isoformat()
            
            # Сохраняем обновленные данные звонка
            with open(CALLS_DB, 'wb') as f:
                pickle.dump(current_calls, f)
            active_calls[call_id] = current_calls[call_id] # Обновляем активные звонки в памяти
            
            return {
                'success': True, 
                'response_text': ai_response_text[:500],
                'used_token': token_key
            }
            
        except Exception as e:
            print(f"Ошибка генерации AI с токеном {token_key}: {str(e)}")
            return {
                'success': False,
                'error': str(e),
                'used_token': token_key
            }

    # Пытаемся использовать токены по порядку
    tokens_to_try = ['primary', 'secondary1', 'secondary2', 'secondary3']
    
    last_error = None
    for token_key in tokens_to_try:
        result = try_generate_with_token(token_key)
        if result['success']:
            return jsonify(result)
        last_error = result['error']
        time.sleep(1)  # Задержка между попытками
    
    # Если все попытки не удались
    error_message = "Генерация ответа не удалась."
    if last_error:
        error_message += f" Последняя ошибка: {last_error}"
    
    return jsonify({
        'success': False,
        'message': error_message
    }), 500
    

from gtts import gTTS
import io

@app.route('/synthesize_speech', methods=['POST'])
def synthesize_speech():
    """Синтезирует речь из текста с использованием gTTS."""
    data = request.json
    text = data.get('text')
    gender = data.get('gender', 'male')

    if not text:
        return jsonify({'success': False, 'message': 'Текст не предоставлен.'}), 400

    try:
        # Ограничиваем длину текста для gTTS
        text = text[:500]
        
        # Язык всегда русский
        lang = 'ru'
        
        # Создаем аудио с помощью gTTS
        tts = gTTS(text=text, lang=lang, slow=False)
        
        # Сохраняем в буфер
        audio_buffer = io.BytesIO()
        tts.write_to_fp(audio_buffer)
        audio_buffer.seek(0)
        
        return send_file(
            audio_buffer,
            mimetype='audio/mpeg',
            as_attachment=False,
            download_name='speech.mp3'
        )
        
    except Exception as e:
        print(f"Ошибка синтеза речи (gTTS): {e}")
        # Резервный вариант - вернуть пустой аудиофайл или сообщение об ошибке
        return jsonify({'success': False, 'message': f'Синтез речи не удался: {e}'}), 500
@app.route('/submit_feedback', methods=['POST'])
def submit_feedback():
    """Сохраняет отзыв пользователя."""
    feedback = request.json.get('feedback')
    if feedback:
        try:
            with open('отзывы.txt', 'a', encoding='utf-8') as f:
                f.write(f"{datetime.now().isoformat()}: {feedback}\n")
            return jsonify({'success': True})
        except Exception as e:
            print(f"Ошибка сохранения отзыва: {e}")
            return jsonify({'success': False, 'message': 'Не удалось сохранить отзыв.'}), 500
    return jsonify({'success': False, 'message': 'Отзыв не предоставлен.'}), 400

@app.route('/404')
def not_found_page():
    return HTML_TEMPLATE, 404

@app.errorhandler(404)
def handle_404(e):
    return redirect(url_for('not_found_page'))

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port, debug=False)
