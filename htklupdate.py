import os
print "UPDATING..."
os.chdir(os.path.dirname(os.path.abspath(__file__)))
os.system('git pull && echo "[UPDATED]:  Restart Your Terminal"')
