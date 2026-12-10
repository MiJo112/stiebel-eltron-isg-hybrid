# Stiebel Eltron ISG (Modbus + Web)

Connect Home Assistant to a Stiebel Eltron or compatible Tecalor ISG over both
local interfaces: Modbus TCP for control and stable values, and the ISG web
interface for the values Modbus does not provide. ISGs without Modbus are read
through the web interface alone. No cloud account or Web-Monitoring
subscription is required.

The integration supports UI setup, DHCP discovery, reconfiguration,
re-authentication and diagnostics that show for every entity whether it is read
from Modbus or from the web interface.

It replaces pail23/stiebel_eltron_isg_component and stiebel_eltron_http. For
installation, migration and troubleshooting, see the
[complete documentation][documentation].

[documentation]: https://github.com/MiJo112/stiebel-eltron-isg-hybrid#readme
