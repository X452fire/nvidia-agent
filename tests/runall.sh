# All checks against stand-ins for NVIDIA and the web, in Git Bash: bash runall.sh (about two minutes). Results go to a temp folder.
cd "$(dirname "$0")"; export PYTHONPATH="$(pwd -W)/lib"; R="$(mktemp -d)"
A="basic coding reasoning both errors failing limits slow stopping notes rolling server"; N="docs attached outage pictures manual automatic edges bin http"; W="parse safety pages flow caps everyone textual failing off http"; G="queue caps nesting context claims orders endings deleting roles rate timeouts stopping http"; K="files key page"; X="geometry settle keys labels parsing safety circles stopkey record working limits asking wrong looking settings whole pages auto glowing hands taken mail noeffect live dialogs shields manual folded"; Z="routing window old search notes sorting measured flow together disk http"; V="wire gate words basic cutting early tools pre trouble ending http"
for s in $K; do (timeout 60 python -B t7.py $s > $R/7$s.txt 2>&1; echo "exit $?" >> $R/7$s.txt) & done
[ "$1" = new ] && { A=""; N=""; Z=""; G=""; }
for s in $A; do (timeout 55 python -B t2.py $s > $R/2$s.txt 2>&1; echo "exit $?" >> $R/2$s.txt) & done
for s in $N; do (timeout 70 python -B t3.py $s > $R/3$s.txt 2>&1; echo "exit $?" >> $R/3$s.txt) & done
for s in $Z; do (timeout 70 python -B t4.py $s > $R/4$s.txt 2>&1; echo "exit $?" >> $R/4$s.txt) & done
for s in $G; do (timeout 60 python -B t5.py $s > $R/5$s.txt 2>&1; echo "exit $?" >> $R/5$s.txt) & done
for s in $W; do (timeout 60 python -B t6.py $s > $R/6$s.txt 2>&1; echo "exit $?" >> $R/6$s.txt) & done; wait
# a second wave, because some of the checks above measure time
for s in $X; do (timeout 70 python -B test_screenctl.py $s > $R/s$s.txt 2>&1; echo "exit $?" >> $R/s$s.txt) & done; wait
# a third one: the voice checks run in real time
for s in $V; do (timeout 58 python -B test_voice.py $s > $R/v$s.txt 2>&1; echo "exit $?" >> $R/v$s.txt) & done; wait
for k in 2:"$A" 3:"$N" 4:"$Z" 5:"$G" 6:"$W" 7:"$K" s:"$X" v:"$V"; do n=0; for s in ${k#*:}; do n=$((n+$(grep -c '^PASS' $R/${k%%:*}$s.txt))); done; echo "t${k%%:*}: $n pass"; done
for k in 2:"$A" 3:"$N" 4:"$Z" 5:"$G" 6:"$W" 7:"$K" s:"$X" v:"$V"; do for s in ${k#*:}; do grep -v "^PASS\|^exit 0" $R/${k%%:*}$s.txt | sed "s/^/${k%%:*}$s: /" | cut -c1-600 | tail -6; done; done
