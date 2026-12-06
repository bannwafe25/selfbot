import asyncio
import html
import re

import speedtest
from pyrogram import filters
from pyrogram.types import Message

from selfbot.listener import handler, reply
from selfbot import fancy
from selfbot.methods.format import ce
from selfbot.module import Module

pattern = re.compile(r"^speed(?:test)?$")


class Speedtest(Module):
    name = "Speedtest"
    cmds = "speed(test)?"
    desc = {
        "?": "Optional",
        "e.g.": "speedtest",
        "Info": "Runs an internet speed test and displays the results.",
    }

    @handler(filters.regex(pattern) & ~reply, 1)
    async def on_message_out(self, event: Message) -> None:
        await self.respond(event, "<code>Running speedtest...</code>")
        try:
            results = await asyncio.to_thread(self.run_speed_test)
            if not results:
                await self.respond(
                    event, "<code>Speedtest failed: No results returned.</code>"
                )
                return

            rich_rows = [
                ("Provider", results.get("isp", "N/A")),
                ("Server", f"{results.get('server_name', 'N/A')} ({results.get('server_country', 'N/A')})"),
                ("Ping", f"{results.get('ping', 0):.2f} ms"),
                ("Download", f"{results.get('download', 0) / 1_000_000:.2f} Mbps"),
                ("Upload", f"{results.get('upload', 0) / 1_000_000:.2f} Mbps"),
            ]
            sent = False
            try:
                import richpyro as rp

                from pyrogram.enums import ButtonStyle as _BS

                blocks = [
                    rp.heading([ce("emo_speed", "⚡"), " ", rp.bold("Speedtest Results")], size=1),
                    rp.divider(),
                    rp.table(
                        [[
                            rp.table_cell(fancy.sans_bold(" Metrik"), is_header=True, align="left"),
                            rp.table_cell(fancy.sans_bold(" Detail Hasil"), is_header=True, align="center"),
                        ]]
                        + [[rp.table_cell(k, align="left"), rp.table_cell(str(v), align="center")] for k, v in rich_rows],
                        bordered=True,
                        striped=True,
                        compact=False,
                    ),
                ]
                lat, lon = results.get("server_lat"), results.get("server_lon")
                if lat and lon:
                    blocks.append(rp.map_block(float(lat), float(lon), zoom=9, cap=rp.caption("Lokasi server")))
                blocks.append(rp.buttons(rp.btn("Tutup", callback_data=b"0", style=_BS.DANGER)))
                sent = await self.send_rich_blocks(event, blocks, query_prefix="speedtest")
            except Exception as _se:
                self.logger.warning(f"speedtest rich map failed: {_se!r}")
            if not sent:
                await self.send_rich(event, "Speedtest Results", rich_rows,
                                     query_prefix="speedtest")
        except Exception as e:
            error_msg = str(e)
            self.logger.error(f"Speedtest failed: {error_msg}")
            await self.respond(
                event,
                (
                    "<b>Speedtest failed:</b>\n"
                    f"<code>{html.escape(error_msg[:200])}</code>"
                ),
            )

    def run_speed_test(self) -> dict:
        try:
            st = speedtest.Speedtest(secure=True)
            st.get_best_server()
            st.download()
            st.upload()
            return {
                "isp": st.results.client.get("isp", "N/A"),
                "server_name": st.results.server.get("name", "N/A"),
                "server_country": st.results.server.get("country", "N/A"),
                "server_lat": st.results.server.get("lat"),
                "server_lon": st.results.server.get("lon"),
                "ping": st.results.ping,
                "download": st.results.download,
                "upload": st.results.upload,
            }
        except AttributeError:
            try:
                return {
                    "isp": st.results["client"].get("isp", "N/A"),
                    "server_name": st.results["server"].get("name", "N/A"),
                    "server_country": st.results["server"].get("country", "N/A"),
                    "server_lat": st.results["server"].get("lat"),
                    "server_lon": st.results["server"].get("lon"),
                    "ping": st.results["ping"],
                    "download": st.results["download"],
                    "upload": st.results["upload"],
                }
            except Exception as e:
                raise Exception(f"Failed to extract speedtest results: {e}") from e
        except Exception as e:
            raise Exception(f"Speedtest execution failed: {e}") from e
