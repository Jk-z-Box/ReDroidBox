"""IPv4-only ADB port with an explicit source policy. Runs without privileges."""

import asyncio, ipaddress, sys, signal, os
from pathlib import Path


def permits(addr, policy):
    ip = ipaddress.IPv4Address(addr)
    return any(ip in n for n in policy)


async def main():
    listen, port, target, *nets = sys.argv[1:]
    policy = [ipaddress.IPv4Network(n) for n in nets]
    clients = {}

    def disconnect():
        addr = Path("/run/rbox-adb/drop").read_text().strip()
        for sock, source in list(clients.items()):
            if addr == source or addr == "all":
                sock.close()

    asyncio.get_running_loop().add_signal_handler(signal.SIGUSR1, disconnect)

    async def pump(src, dst):
        while data := await src.read(65536):
            dst.write(data)
            await dst.drain()

    async def accept(r, w):
        source = w.get_extra_info("peername")[0]
        if not permits(source, policy) or len(clients) >= 32:
            w.close()
            return
        clients[w] = source
        print("ADB peer connected", source, flush=True)
        peer = None
        try:
            sr, peer = await asyncio.wait_for(asyncio.open_connection(target, 5555), 6)
            tasks = [asyncio.create_task(pump(r, peer)), asyncio.create_task(pump(sr, w))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for job in tasks:
                job.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        except (OSError, TimeoutError):
            pass
        finally:
            if peer:
                peer.close()
            w.close()
            clients.pop(w, None)

    async with await asyncio.start_server(accept, listen, int(port)) as srv:
        await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
