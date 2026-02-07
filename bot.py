import requests
import time
import random
import threading
import os
from datetime import datetime
from flask import Flask, request

app = Flask(__name__)

# ================= CONFIG =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8407116623:AAHBQRT4s6qyO15UUdJ_qxk8as4GYoPxtjE")
ALLOW_ALL_USERS = os.environ.get("ALLOW_ALL_USERS", "true").lower() == "true"

# Store allowed users (empty means all users allowed)
allowed_users = set()

# New Wingo 1-minute API
API_URL = "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json"
API_PARAMS = {
    "ts": None  # Will be updated dynamically with timestamp
}

# ================= STATE ==================
prediction_active = False
last_issue = None
last_prediction = None
last_number = None
prediction_thread = None

# User-specific statistics
user_stats = {}  # Format: {user_id: {"win": 0, "loss": 0, "total": 0}}

# ================= STICKERS ===============
STICKERS = {
    "win": "CAACAgIAAxkBAAIBQ2dkb8Vl7pURt33oN_P9u2mK1QcaAAKaGQACu41BSxtb_J4YlDT5MAQ",
    "loss": "CAACAgIAAxkBAAIBRWdkb87q1tzC8oM5AMUOPKtWYSFzAAJOGQACu41BSzQ-v5bbmlRQMAQ",
    "start": "CAACAgIAAxkBAAIBR2dkb-gKclV0BAGZepn_Wm8dW1CEAAJXGQACu41BSwRQzfSMq06oMAQ",
    "stop": "CAACAgIAAxkBAAIBSWdkb_Tm3RtpNSJ7GplKk_qHYpS2AAKYGQACu41BSzrxT0hYjJcQMAQ",
    "ghost": "CAACAgIAAxkBAAIBTWdkcBDywTZssi_nfF96o-4Svn4CAAIZGQACu41BS0Xvcn7wE9_iMAQ"
}

# ================= UTIL ===================
def send_message(chat_id, text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"})
    except Exception as e:
        print(f"Send message error: {e}")

def send_sticker(chat_id, sticker_id):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendSticker"
    try:
        requests.post(url, json={"chat_id": chat_id, "sticker": sticker_id})
    except Exception as e:
        print(f"Send sticker error: {e}")

def is_user_allowed(user_id):
    if ALLOW_ALL_USERS:
        return True
    return str(user_id) in allowed_users

def fetch_data():
    try:
        # Generate current timestamp for API
        current_ts = int(time.time() * 1000)
        API_PARAMS["ts"] = current_ts
        
        r = requests.get(API_URL, params=API_PARAMS, timeout=10)
        data = r.json()
        
        # Parse the response based on the new API structure
        if "data" in data and "list" in data["data"]:
            return data["data"]["list"]
        else:
            return []
    except Exception as e:
        print(f"API Error: {e}")
        return []

def is_big(n):
    return 5 <= n <= 9

def is_small(n):
    return 0 <= n <= 4

def get_countdown():
    """Calculate time until next draw (1-minute intervals)"""
    now = datetime.now()
    seconds = now.second
    remaining = 60 - seconds
    return remaining

def get_user_stats(user_id):
    """Get user statistics"""
    user_id = str(user_id)
    if user_id not in user_stats:
        user_stats[user_id] = {"win": 0, "loss": 0, "total": 0}
    return user_stats[user_id]

def update_user_stats(user_id, result):
    """Update user statistics"""
    stats = get_user_stats(user_id)
    stats["total"] += 1
    if result == "WIN ✅":
        stats["win"] += 1
    else:
        stats["loss"] += 1

def get_user_accuracy(user_id):
    """Calculate user accuracy"""
    stats = get_user_stats(user_id)
    total = stats["win"] + stats["loss"]
    if total == 0:
        return "0%"
    return f"{round((stats['win'] / total) * 100, 2)}%"

# ================= GHOST PREDICTION LOGIC ===========
class GhostPredictor:
    def __init__(self):
        self.patterns = []
        self.history = []
        self.ghost_patterns_detected = 0
        
    def analyze_ghost_patterns(self, data):
        """Advanced ghost pattern recognition for 1-minute draws"""
        numbers = [int(x["number"]) for x in data[:50]]
        self.history = numbers[:30]
        
        ghost_patterns = {
            "time_based_pattern": 0,
            "mirror_pattern": 0,
            "skip_pattern": 0,
            "cluster_ghost": 0,
            "alternating_ghost": 0
        }
        
        if len(numbers) < 10:
            return ghost_patterns
        
        # Time-based pattern analysis (for 1-minute draws)
        minute_patterns = []
        current_minute = datetime.now().minute
        
        # Analyze patterns based on minute position
        for i in range(len(numbers)):
            pattern_score = 0
            if i > 0:
                # Check for repeating patterns
                if numbers[i] == numbers[i-1]:
                    pattern_score += 2
                
                # Check for sequential patterns
                if abs(numbers[i] - numbers[i-1]) == 1:
                    pattern_score += 1
                
                # Check for opposite patterns (big/small alternation)
                if is_big(numbers[i]) != is_big(numbers[i-1]):
                    pattern_score += 1.5
                
            minute_patterns.append(pattern_score)
        
        if minute_patterns:
            ghost_patterns["time_based_pattern"] = sum(minute_patterns) / len(minute_patterns)
        
        # Mirror pattern detection
        mirror_count = 0
        for i in range(len(numbers)-1):
            if numbers[i] + numbers[i+1] == 9:  # Mirror sum to 9
                mirror_count += 1
        ghost_patterns["mirror_pattern"] = mirror_count / max(len(numbers)-1, 1)
        
        # Skip pattern detection (for fast-paced 1-min draws)
        skip_count = 0
        for i in range(len(numbers)-2):
            if numbers[i] == numbers[i+2] and numbers[i] != numbers[i+1]:
                skip_count += 1
        ghost_patterns["skip_pattern"] = skip_count / max(len(numbers)-2, 1)
        
        # Cluster ghost detection
        clusters = []
        current_cluster = 1
        current_type = is_big(numbers[0])
        
        for i in range(1, len(numbers)):
            if is_big(numbers[i]) == current_type:
                current_cluster += 1
            else:
                clusters.append(current_cluster)
                current_cluster = 1
                current_type = is_big(numbers[i])
        
        if clusters:
            ghost_patterns["cluster_ghost"] = max(clusters) / 5
        
        # Alternating ghost pattern
        alternations = 0
        for i in range(1, len(numbers)):
            if is_big(numbers[i]) != is_big(numbers[i-1]):
                alternations += 1
        ghost_patterns["alternating_ghost"] = alternations / len(numbers)
        
        return ghost_patterns
    
    def calculate_ghost_probability(self, data):
        """Calculate probability using ghost algorithms"""
        numbers = [int(x["number"]) for x in data[:30]]
        
        if len(numbers) < 5:
            return 0.5
        
        # Ghost Algorithm 1: Fast Pattern Recognition
        recent = numbers[:10]
        if len(recent) >= 3:
            # Check for repeating patterns in fast draws
            pattern_score = 0
            for i in range(len(recent)-2):
                if recent[i] == recent[i+2]:
                    pattern_score += 1
            fast_pattern_prob = pattern_score / max(len(recent)-2, 1)
        else:
            fast_pattern_prob = 0.5
        
        # Ghost Algorithm 2: Minute-based prediction
        current_minute = datetime.now().minute
        minute_based_prob = 0.5
        
        if len(numbers) > 0:
            # Analyze numbers at similar minute positions
            minute_positions = []
            for i, num in enumerate(numbers):
                if i % 10 == current_minute % 10:
                    minute_positions.append(num)
            
            if minute_positions:
                big_in_minute = sum(1 for n in minute_positions if is_big(n))
                minute_based_prob = big_in_minute / len(minute_positions)
        
        # Ghost Algorithm 3: Hot/Cold numbers for fast draws
        all_numbers = [int(x["number"]) for x in data[:100]]
        frequency = {i: all_numbers.count(i) for i in range(10)}
        
        # Recent hot numbers (last 20 draws)
        recent_numbers = numbers[:20]
        recent_hot = {}
        for n in recent_numbers:
            recent_hot[n] = recent_hot.get(n, 0) + 1
        
        # Ghost logic: If a number is hot in recent but cold overall, it might appear
        ghost_scores = []
        for num in range(10):
            recent_score = recent_hot.get(num, 0) / max(len(recent_numbers), 1)
            overall_score = frequency.get(num, 0) / max(len(all_numbers), 1)
            
            # Ghost prediction: numbers with medium frequency are more likely
            ghost_score = abs(0.1 - overall_score)  # Distance from average
            ghost_scores.append(ghost_score)
        
        if ghost_scores:
            ghost_prob = sum(ghost_scores) / len(ghost_scores)
        else:
            ghost_prob = 0.5
        
        # Weighted average for final probability
        weights = [0.3, 0.3, 0.4]  # Adjust weights for 1-minute draws
        probabilities = [fast_pattern_prob, minute_based_prob, ghost_prob]
        
        final_prob = sum(w * p for w, p in zip(weights, probabilities))
        
        return final_prob
    
    def predict(self, data):
        """Make ghost prediction with confidence score"""
        probability = self.calculate_ghost_probability(data)
        ghost_patterns = self.analyze_ghost_patterns(data)
        
        # Adjust probability based on ghost patterns
        pattern_adjustment = 0
        if ghost_patterns["mirror_pattern"] > 0.3:
            pattern_adjustment += 0.1
        if ghost_patterns["skip_pattern"] > 0.2:
            pattern_adjustment += 0.08
        if ghost_patterns["cluster_ghost"] > 0.4:
            pattern_adjustment -= 0.1
        
        adjusted_prob = probability + pattern_adjustment
        adjusted_prob = max(0.1, min(0.9, adjusted_prob))  # Keep within bounds
        
        confidence = 0
        
        if adjusted_prob > 0.58:
            prediction = "BIG 🟢"
            confidence = int((adjusted_prob - 0.5) * 200)
            specific_num = self.refine_ghost_number("BIG", data)
        elif adjusted_prob < 0.42:
            prediction = "SMALL 🔴"
            confidence = int((0.5 - adjusted_prob) * 200)
            specific_num = self.refine_ghost_number("SMALL", data)
        else:
            # Ghost intuition for uncertain cases
            if ghost_patterns["time_based_pattern"] > 0.5:
                # Use minute-based intuition
                current_second = datetime.now().second
                if current_second % 2 == 0:
                    prediction = "BIG 🟢"
                    specific_num = random.randint(5, 9)
                else:
                    prediction = "SMALL 🔴"
                    specific_num = random.randint(0, 4)
                confidence = 55
            else:
                # Ghost random with slight bias
                if random.random() > 0.45:
                    prediction = "BIG 🟢"
                    specific_num = random.randint(5, 9)
                else:
                    prediction = "SMALL 🔴"
                    specific_num = random.randint(0, 4)
                confidence = 50
        
        # Boost confidence for strong ghost patterns
        if ghost_patterns["mirror_pattern"] > 0.4 or ghost_patterns["skip_pattern"] > 0.3:
            confidence = min(95, confidence + 15)
        
        # Ensure confidence is between 50-95
        confidence = max(50, min(95, confidence))
        
        self.ghost_patterns_detected = sum(1 for v in ghost_patterns.values() if v > 0.3)
        
        return prediction, confidence, specific_num, ghost_patterns
    
    def refine_ghost_number(self, prediction_type, data):
        """Refine specific number using ghost logic"""
        recent_numbers = [int(x["number"]) for x in data[:15]]  # Shorter window for fast draws
        
        if prediction_type == "BIG":
            available = [n for n in range(5, 10)]
            # Ghost logic: Avoid recently appeared but consider patterns
            if len(recent_numbers) >= 3:
                # Look for mirror numbers
                last_num = recent_numbers[0]
                mirror_num = 9 - last_num
                if mirror_num in available:
                    return mirror_num
                
                # Look for skip patterns
                if len(recent_numbers) >= 3:
                    if recent_numbers[0] == recent_numbers[2] and recent_numbers[0] in available:
                        return recent_numbers[0]
            
            # Fallback: least common in recent
            recent_big = [n for n in recent_numbers if is_big(n)]
            if recent_big:
                counts = {n: recent_big.count(n) for n in available}
                least_common = min(counts.items(), key=lambda x: x[1])[0]
                return least_common
            else:
                return random.randint(5, 9)
        else:  # SMALL
            available = [n for n in range(0, 5)]
            if len(recent_numbers) >= 3:
                # Ghost logic for small numbers
                last_num = recent_numbers[0]
                if last_num >= 5:  # If last was big, small might be complementary
                    complement = 4 - (last_num - 5)
                    if complement in available:
                        return complement
                
                # Check for sequential patterns
                if len(recent_numbers) >= 2:
                    diff = recent_numbers[0] - recent_numbers[1]
                    predicted = recent_numbers[0] + diff
                    if predicted in available:
                        return predicted
            
            # Fallback: least common in recent
            recent_small = [n for n in recent_numbers if is_small(n)]
            if recent_small:
                counts = {n: recent_small.count(n) for n in available}
                least_common = min(counts.items(), key=lambda x: x[1])[0]
                return least_common
            else:
                return random.randint(0, 4)

# Global prediction state
prediction_state = {
    "active": False,
    "thread": None,
    "last_issue": None,
    "last_prediction": None,
    "last_number": None,
    "predictor": GhostPredictor(),
    "user_sessions": {}  # {user_id: {"last_issue": None, "last_prediction": None, ...}}
}

# ================= TELEGRAM WEBHOOK =============
@app.route('/webhook', methods=['POST'])
def webhook():
    data = request.get_json()
    
    if "message" not in data:
        return "OK"
    
    message = data["message"]
    user_id = str(message["from"]["id"])
    chat_id = message["chat"]["id"]
    text = message.get("text", "")
    
    if not is_user_allowed(user_id):
        send_message(chat_id, "❌ You are not authorized to use this bot.")
        return "OK"
    
    # Handle commands
    if text.startswith("/"):
        handle_command(chat_id, user_id, text)
    
    return "OK"

def handle_command(chat_id, user_id, command):
    global prediction_state
    
    user_session = prediction_state["user_sessions"].get(user_id, {
        "last_issue": None,
        "last_prediction": None,
        "last_number": None,
        "predictor": GhostPredictor()
    })
    
    if command == "/start":
        send_welcome(chat_id, user_id)
        
    elif command == "/predict":
        if not prediction_state["active"]:
            prediction_state["active"] = True
            send_sticker(chat_id, STICKERS["ghost"])
            
            # Start prediction thread if not running
            if prediction_state["thread"] is None or not prediction_state["thread"].is_alive():
                prediction_state["thread"] = threading.Thread(target=prediction_loop, daemon=True)
                prediction_state["thread"].start()
            
            # Initialize user session
            prediction_state["user_sessions"][user_id] = user_session
            
            send_message(chat_id,
                "👻 <b>GHOST PREDICTION MODE ACTIVATED</b> 👻\n\n"
                "⚡ <b>1-Minute Draw System: ONLINE</b>\n"
                "🔮 Ghost Pattern Recognition: <b>ENABLED</b>\n"
                "🎯 Fast-Paced Prediction: <b>RUNNING</b>\n"
                "⏱️ Countdown Tracking: <b>ACTIVE</b>\n\n"
                "🔹 Use /stop to pause predictions\n"
                "🔹 Auto-predicts every 20 seconds\n"
                "🔹 Tracks countdown to next draw"
            )
        else:
            send_message(chat_id, "⚠️ Ghost predictions are already running!\nUse /stop to pause.")
            
    elif command == "/stop":
        prediction_state["active"] = False
        send_sticker(chat_id, STICKERS["stop"])
        
        stats = get_user_stats(user_id)
        accuracy = get_user_accuracy(user_id)
        
        send_message(chat_id,
            "⏸️ <b>GHOST MODE DEACTIVATED</b>\n\n"
            f"📊 Your Statistics:\n"
            f"✅ Wins: {stats['win']}\n"
            f"❌ Losses: {stats['loss']}\n"
            f"📈 Accuracy: {accuracy}\n"
            f"⏱️ Next Draw In: {get_countdown()}s\n\n"
            "Use /predict to restart"
        )
        
    elif command == "/stats":
        send_stats(chat_id, user_id)
        
    elif command == "/help":
        send_help(chat_id)

def send_welcome(chat_id, user_id):
    welcome_msg = (
        "👻 <b>GHOST PREDICTION BOT</b> 👻\n\n"
        "⚡ 1-Minute Draw Prediction System\n"
        "🔮 Advanced Ghost Pattern Recognition\n"
        "⏱️ Real-time Countdown Tracking\n\n"
        "<b>Available Commands:</b>\n"
        "/predict - Start ghost predictions\n"
        "/stop - Stop predictions\n"
        "/stats - Show your statistics\n"
        "/help - Show help message\n\n"
        "🔹 Updates every 20 seconds\n"
        "🔹 Countdown to next draw\n"
        "🔹 Win/Loss tracking with stickers\n"
        "🔹 Ghost number predictions\n\n"
        "<i>Type /predict to summon the ghost!</i>"
    )
    send_message(chat_id, welcome_msg)

def send_stats(chat_id, user_id):
    stats = get_user_stats(user_id)
    accuracy = get_user_accuracy(user_id)
    countdown = get_countdown()
    
    stats_msg = (
        f"📊 <b>YOUR GHOST STATISTICS</b>\n\n"
        f"✅ Total Wins: <b>{stats['win']}</b>\n"
        f"❌ Total Losses: <b>{stats['loss']}</b>\n"
        f"🎯 Your Accuracy: <b>{accuracy}</b>\n"
        f"📈 Total Predictions: <b>{stats['total']}</b>\n"
        f"⏱️ Next Draw In: <b>{countdown}s</b>\n\n"
        f"⚡ Status: {'ACTIVE 👻' if prediction_state['active'] else 'INACTIVE 🔴'}\n"
        f"🕐 Last Update: {datetime.now().strftime('%H:%M:%S')}\n\n"
        f"<i>Use /predict to summon the ghost!</i>"
    )
    send_message(chat_id, stats_msg)

def send_help(chat_id):
    help_msg = (
        "🤖 <b>GHOST PREDICTION BOT HELP</b>\n\n"
        "<b>How to use:</b>\n"
        "1. Type /predict to start predictions\n"
        "2. Bot will automatically predict every 20 seconds\n"
        "3. Results update after each draw\n"
        "4. Type /stop to pause predictions\n\n"
        "<b>Features:</b>\n"
        "• 1-minute draw predictions\n"
        "• Ghost pattern analysis\n"
        "• Specific number predictions\n"
        "• Real-time countdown\n"
        "• Win/loss tracking\n"
        "• Custom statistics\n\n"
        "<b>Commands:</b>\n"
        "/predict - Start predictions\n"
        "/stop - Stop predictions\n"
        "/stats - View your stats\n"
        "/help - Show this message\n\n"
        "<i>The bot works 24/7 on Render cloud!</i>"
    )
    send_message(chat_id, help_msg)

# ================= PREDICTION LOOP ==========
def prediction_loop():
    """Main prediction loop that runs for all users"""
    while prediction_state["active"]:
        try:
            data = fetch_data()
            if not data:
                time.sleep(5)
                continue
                
            latest = data[0]
            issue = latest.get("issueNumber", latest.get("issue", "Unknown"))
            number = int(latest["number"])
            
            # Update predictions for all active users
            for user_id, user_session in list(prediction_state["user_sessions"].items()):
                try:
                    update_user_prediction(user_id, user_session, issue, number, data)
                except Exception as e:
                    print(f"Error updating user {user_id}: {e}")
            
            time.sleep(20)
            
        except Exception as e:
            print(f"Prediction loop error: {e}")
            time.sleep(10)

def update_user_prediction(user_id, user_session, issue, number, data):
    """Update prediction for a specific user"""
    chat_id = user_id  # Using user_id as chat_id for private messages
    
    # Check previous prediction
    if user_session["last_issue"] is not None and user_session["last_prediction"] is not None:
        result = check_user_result(user_id, number, user_session["last_prediction"])
        
        # Send result
        if result == "WIN ✅":
            send_sticker(chat_id, STICKERS["win"])
            win_msg = "🎉 <b>GHOST PREDICTION WIN!</b> 🎉"
        else:
            send_sticker(chat_id, STICKERS["loss"])
            win_msg = "💔 <b>Ghost will return!</b>"
        
        countdown = get_countdown()
        result_msg = (
            f"═══════════════════════\n"
            f"👻 <b>GHOST RESULT UPDATE</b>\n"
            f"═══════════════════════\n\n"
            f"🆔 Period: {user_session['last_issue']}\n"
            f"🎲 Actual Number: <b>{number}</b>\n"
            f"👻 Predicted: {user_session['last_prediction']}\n"
            f"🔢 Ghost Guess: <b>{user_session['last_number']}</b>\n\n"
            f"🏆 Result: <b>{result}</b>\n"
            f"{win_msg}\n\n"
            f"📈 Your Accuracy: {get_user_accuracy(user_id)}\n"
            f"⏱️ Next Draw In: <b>{countdown}s</b>"
        )
        send_message(chat_id, result_msg)
    
    # Make new prediction
    predictor = user_session["predictor"]
    prediction, confidence, specific_num, ghost_patterns = predictor.predict(data)
    
    # Prepare prediction message
    current_time = datetime.now().strftime("%H:%M:%S")
    countdown = get_countdown()
    prediction_type = "🟢 BIG (5-9)" if "BIG" in prediction else "🔴 SMALL (0-4)"
    
    # Format ghost patterns
    patterns_detected = []
    for pattern_name, value in ghost_patterns.items():
        if value > 0.25:
            patterns_detected.append(f"• {pattern_name.replace('_', ' ').title()}: {value:.2f}")
    
    stats = get_user_stats(user_id)
    
    pred_msg = (
        f"═══════════════════════\n"
        f"👻 <b>YOUR GHOST PREDICTION</b>\n"
        f"═══════════════════════\n\n"
        f"🆔 Next Period: {issue}\n"
        f"⏰ Time: {current_time}\n"
        f"⏱️ Countdown: <b>{countdown}s</b>\n\n"
        f"🔮 Ghost Prediction: <b>{prediction}</b>\n"
        f"🔢 Ghost Number: <b>{specific_num}</b>\n"
        f"📈 Ghost Confidence: <b>{confidence}%</b>\n"
        f"🎲 Range: {prediction_type}\n\n"
        f"⚡ Ghost Pattern Analysis:\n"
    )
    
    if patterns_detected:
        pred_msg += "\n".join(patterns_detected[:3]) + "\n"
    else:
        pred_msg += "• No strong patterns detected\n"
    
    pred_msg += (
        f"\n📊 Your Ghost Stats:\n"
        f"✅ Wins: {stats['win']} | ❌ Losses: {stats['loss']}\n"
        f"🎯 Your Accuracy: {get_user_accuracy(user_id)}\n"
        f"👻 Patterns Detected: {predictor.ghost_patterns_detected}\n\n"
        f"<i>Ghost will update in 20 seconds...</i>"
    )
    
    send_message(chat_id, pred_msg)
    
    # Update user session
    user_session["last_issue"] = issue
    user_session["last_prediction"] = prediction
    user_session["last_number"] = specific_num
    prediction_state["user_sessions"][user_id] = user_session

def check_user_result(user_id, actual_number, prediction):
    """Check if user's prediction was correct"""
    actual_big = is_big(actual_number)
    predicted_big = "BIG" in prediction
    
    result = "WIN ✅" if actual_big == predicted_big else "LOSS ❌"
    update_user_stats(user_id, result)
    
    return result

# ================= HEALTH CHECK =============
@app.route('/health', methods=['GET'])
def health_check():
    return "Bot is running!", 200

@app.route('/')
def home():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Ghost Prediction Bot</title>
        <style>
            body {
                font-family: Arial, sans-serif;
                background-color: #0f0f23;
                color: #00ff00;
                text-align: center;
                padding: 50px;
            }
            .container {
                max-width: 800px;
                margin: 0 auto;
                background-color: #1a1a2e;
                padding: 30px;
                border-radius: 10px;
                border: 2px solid #00ff00;
            }
            h1 {
                color: #00ff00;
                text-shadow: 0 0 10px #00ff00;
            }
            .status {
                color: #00ff00;
                font-weight: bold;
                animation: pulse 2s infinite;
            }
            @keyframes pulse {
                0% { opacity: 1; }
                50% { opacity: 0.7; }
                100% { opacity: 1; }
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>👻 GHOST PREDICTION BOT 👻</h1>
            <p class="status">⚡ Status: RUNNING 24/7</p>
            <p>🎯 1-Minute Draw Predictions</p>
            <p>🔮 Advanced Ghost Pattern Recognition</p>
            <p>⏱️ Real-time Countdown Tracking</p>
            <p>📊 User Statistics Tracking</p>
            <br>
            <p>🤖 Bot Token: Configured</p>
            <p>🌐 Webhook: Active</p>
            <p>🕐 Last Check: {}</p>
            <br>
            <p><i>Bot is running on Render cloud platform</i></p>
        </div>
    </body>
    </html>
    """.format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

# ================= WEBHOOK SETUP ============
def set_webhook():
    """Set Telegram webhook URL"""
    webhook_url = f"https://your-render-app.onrender.com/webhook"
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook"
    payload = {
        "url": webhook_url,
        "drop_pending_updates": True
    }
    
    try:
        response = requests.post(url, json=payload)
        if response.status_code == 200:
            print(f"Webhook set successfully: {webhook_url}")
        else:
            print(f"Failed to set webhook: {response.text}")
    except Exception as e:
        print(f"Webhook setup error: {e}")

# ================= MAIN =====================
def main():
    print("👻 Ghost Prediction Bot Starting...")
    print(f"🤖 Bot Token: {BOT_TOKEN[:10]}...")
    print(f"🌐 Allow All Users: {ALLOW_ALL_USERS}")
    print("⚡ Bot will run 24/7 on Render!")
    
    # Set webhook when starting
    set_webhook()
    
    # Send startup notification to admin (optional)
    # You can add your Telegram ID here
    admin_id = None  # Replace with your Telegram ID if desired
    
    if admin_id:
        send_message(admin_id, "👻 Ghost Prediction Bot has started on Render!\n"
                              f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                              "⚡ Status: RUNNING 24/7")

if __name__ == "__main__":
    main()
    # Run Flask app
    app.run(host="0.0.0.0", port=10000, debug=False)