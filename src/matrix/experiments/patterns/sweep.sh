#!/bin/sh
# Sweeps of the line conditions, fixed against learned f_clk.
#   sh sweep.sh sweeps.txt > sweeps_out.txt   (lines: mode image fsent fconfig ppm drift seed)
# Images: python3 mkgrey.py c60.grey circle 60 filled 100.3 99.7 0 1 > c60.ref
#         python3 mkgrey.py c60b.grey circle 60 filled 100.3 99.7 0 1 boundary > c60b.ref
one() {
  mode=$1; img=$2; fs=$3; fc=$4; ppm=$5; d=$6; seed=$7
  nl=netlist_pat; [ $mode = learned ] && nl=netlist_pat_learned
  r=$(./sim_pat $nl.txt $img.grey 200 200 $fs $fc $ppm 1 1 $d $seed ${nl}_probes.txt)
  ref=$(cut -d' ' -f4- $img.ref); got=$(echo "$r" | cut -d' ' -f3- | sed 's/ fclk=.*//')
  ok=no; [ "$ref" = "$got" ] && ok=yes
  echo "$mode $img sent=$fs config=$fc ppm=$ppm drift=$d -> $(echo "$r" | cut -d' ' -f1-2) counts_exact=$ok $(echo "$r" | grep -o 'Sh=[0-9?]* Sv=[0-9?]* Dp=[0-9?]* Dn=[0-9?]*')"
}
[ "$1" = "--one" ] && { shift; one "$@"; exit; }
xargs -P2 -L1 sh "$0" --one < "$1"
