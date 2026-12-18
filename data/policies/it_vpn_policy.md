# GoAified IT Support and VPN Access Policy

## Corporate VPN Access and MFA
All remote connections to staging, production, or internal Git/CI environments must route through the GoAified WireGuard Corporate VPN with hardware-key or TOTP Multi-Factor Authentication (MFA) enabled. Split tunneling is disabled on engineering laptops. If VPN authentication fails after 5 attempts, the account locks automatically for 15 minutes and requires an IT Helpdesk unlock ticket.

## Laptop Provisioning and Hardware Replacement
Standard engineering laptops are refreshed every 36 months. Hardware damage, battery swelling, or lost devices must be reported to IT Security within 2 hours by filing a Critical priority IT ticket.

## Software Installation and Admin Privileges
Employees may install approved developer tools from the Self-Service Enterprise Catalog. Local administrator privileges are time-boxed to 4 hours via Just-In-Time (JIT) elevation and require an approved IT ticket referencing a business justification.
