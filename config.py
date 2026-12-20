import os

API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
STRING_SESSION = os.getenv("STRING_SESSION", "")
LOG_GROUP_ID = int(os.getenv("LOG_GROUP_ID", "0"))
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
MONGO_DB_URI = os.getenv("MONGO_DB_URI", "")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "YashMusicDB")
PORT = int(os.getenv("PORT", "10000"))

# Start message ke buttons ke links (support group / update channel / owner)
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/YashProjectSupportBot")
CHANNEL_URL = os.getenv("CHANNEL_URL", "")
OWNER_URL = SUPPORT_URL

# Render apne aap yeh env variable deta hai (e.g. https://your-app.onrender.com)
# Used only to identify a Render deployment.
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "")


# Assistant (userbot) ka username — /play chalne par bot check karta hai ki
# yeh account group mein hai ya nahi, aur agar nahi hai to isi username se
# (ya invite link se) join karwane ki koshish karta hai.
ASSISTANT_USERNAME = os.getenv("ASSISTANT_USERNAME", "").lstrip("@")
