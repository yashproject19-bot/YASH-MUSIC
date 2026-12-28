import asyncio
import logging
import os
import time
from typing import Union
from uuid import uuid4

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Voice

import config
from ShrutixMusic import nand
from ShrutixMusic.core.storage import discard_file, ensure_space, is_enospc, reclaim
from ShrutixMusic.utils.formatters import (
    check_duration,
    convert_bytes,
    get_readable_time,
    seconds_to_min,
)

LOGGER = logging.getLogger(__name__)


def _expected_size(message):
    for attr in ("audio", "voice", "video", "document"):
        media = getattr(message, attr, None)
        size = getattr(media, "file_size", None)
        if size:
            return int(size)
    return 0


class TeleAPI:
    def __init__(self):
        self.chars_limit = 4096
        self.sleep = 5

    async def send_split_text(self, message, string):
        n = self.chars_limit
        out = [(string[i : i + n]) for i in range(0, len(string), n)]
        j = 0
        for x in out:
            if j <= 2:
                j += 1
                await message.reply_text(x)
        return True

    async def get_link(self, message):
        return message.link

    async def get_filename(self, file, audio: Union[bool, str] = None):
        try:
            file_name = file.file_name
            if file_name is None:
                file_name = "ᴛᴇʟᴇɢʀᴀᴍ ᴀᴜᴅɪᴏ" if audio else "ᴛᴇʟᴇɢʀᴀᴍ ᴠɪᴅᴇᴏ"
        except:
            file_name = "ᴛᴇʟᴇɢʀᴀᴍ ᴀᴜᴅɪᴏ" if audio else "ᴛᴇʟᴇɢʀᴀᴍ ᴠɪᴅᴇᴏ"
        return file_name

    async def get_duration(self, file):
        try:
            dur = seconds_to_min(file.duration)
        except:
            dur = "Unknown"
        return dur

    async def get_duration(self, filex, file_path):
        try:
            dur = seconds_to_min(filex.duration)
        except:
            try:
                dur = await asyncio.get_event_loop().run_in_executor(
                    None, check_duration, file_path
                )
                dur = seconds_to_min(dur)
            except:
                return "Unknown"
        return dur

    async def get_filepath(
        self,
        audio: Union[bool, str] = None,
        video: Union[bool, str] = None,
    ):
        if audio:
            try:
                file_name = (
                    audio.file_unique_id
                    + "."
                    + (
                        (audio.file_name.split(".")[-1])
                        if (not isinstance(audio, Voice))
                        else "ogg"
                    )
                )
            except:
                file_name = audio.file_unique_id + "." + "ogg"
            file_name = os.path.join(os.path.realpath("downloads"), file_name)
        if video:
            try:
                file_name = (
                    video.file_unique_id + "." + (video.file_name.split(".")[-1])
                )
            except:
                file_name = video.file_unique_id + "." + "mp4"
            file_name = os.path.join(os.path.realpath("downloads"), file_name)
        return file_name

    async def download(self, _, message, mystic, fname):
        lower = [0, 8, 17, 38, 64, 77, 96]
        higher = [5, 10, 20, 40, 66, 80, 99]
        checker = [5, 10, 20, 40, 66, 80, 99]
        speed_counter = {}
        expected = _expected_size(message.reply_to_message)
        if os.path.isfile(fname):
            cached_size = os.path.getsize(fname)
            if cached_size > 0 and (not expected or cached_size == expected):
                return True
            discard_file(fname)
        temp_name = f"{fname}.{uuid4().hex[:8]}.part"

        async def down_load():
            async def progress(current, total):
                if current == total:
                    return
                current_time = time.time()
                start_time = speed_counter.get(message.id)
                check_time = max(current_time - start_time, 0.001)
                upl = InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                text="ᴄᴀɴᴄᴇʟ",
                                callback_data="stop_downloading",
                            ),
                        ]
                    ]
                )
                percentage = current * 100 / max(total, 1)
                percentage = str(round(percentage, 2))
                speed = current / check_time
                eta = int((total - current) / speed)
                eta = get_readable_time(eta)
                if not eta:
                    eta = "0 sᴇᴄᴏɴᴅs"
                total_size = convert_bytes(total)
                completed_size = convert_bytes(current)
                speed = convert_bytes(speed)
                percentage = int((percentage.split("."))[0])
                for counter in range(7):
                    low = int(lower[counter])
                    high = int(higher[counter])
                    check = int(checker[counter])
                    if low < percentage <= high:
                        if high == check:
                            try:
                                await mystic.edit_text(
                                    text=_["tg_1"].format(
                                        nand.mention,
                                        total_size,
                                        completed_size,
                                        str(percentage),
                                        speed,
                                        eta,
                                    ),
                                    reply_markup=upl,
                                )
                                checker[counter] = 100
                            except:
                                pass

            loop = asyncio.get_running_loop()
            if not await loop.run_in_executor(
                None, ensure_space, _expected_size(message.reply_to_message)
            ):
                LOGGER.error("Not enough free disk space for the Telegram download")
                try:
                    await mystic.edit_text(_["tg_3"])
                except Exception:
                    await nand.send_message(message.chat.id, _["tg_3"])
                return False

            speed_counter[message.id] = time.time()
            try:
                await nand.download_media(
                    message.reply_to_message,
                    file_name=temp_name,
                    progress=progress,
                )
                size = os.path.getsize(temp_name) if os.path.isfile(temp_name) else 0
                if size <= 0 or (expected and size != expected):
                    raise OSError("Telegram returned an empty or incomplete file")
                os.replace(temp_name, fname)
                try:
                    elapsed = get_readable_time(
                        int(int(time.time()) - int(speed_counter[message.id]))
                    )
                except:
                    elapsed = "0 sᴇᴄᴏɴᴅs"
                try:
                    await mystic.edit_text(_["tg_2"].format(elapsed))
                except Exception:
                    pass
                return True
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.exception("Telegram media download failed")
                if is_enospc(exc):
                    await loop.run_in_executor(None, reclaim)
                try:
                    await mystic.edit_text(_["tg_3"])
                except Exception:
                    await nand.send_message(message.chat.id, _["tg_3"])
                return False
            finally:
                try:
                    os.remove(temp_name)
                except OSError:
                    pass

        task = asyncio.create_task(down_load())
        config.lyrical[mystic.id] = task
        try:
            return await task
        finally:
            config.lyrical.pop(mystic.id, None)
