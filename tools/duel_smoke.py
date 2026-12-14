import sys
sys.path.insert(0, ".")
from hackti_app.duel import Duel

CASES = {
    "red": [
        "nmap -sV 203.0.113.10",
        "proxy rotate",
        "hydra -l admin -P rockyou.txt ssh://203.0.113.10",
        "ssh admin@203.0.113.10",
        "cat /var/www/html/flag.txt",
        "cat /var/www/html/config.php",
        'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
    ],
    "blue": [
        "alerts",
        "reset ssh",
        "iptables -A INPUT -s 203.0.113.77 -j DROP",
        "patch upload",
        "trace",
        "trace",
        "trace",
    ],
}

for side, commands in CASES.items():
    print("===", side, "===")
    duel = Duel(side)
    for command in commands:
        if duel.winner:
            break
        print(">", command)
        for line in duel.command(command):
            print("  ", line.text)
        print("  ", duel.status())
    print("winner", duel.winner)
