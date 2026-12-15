#!/bin/sh
# Bit-exact check: random shapes through the chip simulation, every pattern count against signature.py.
#   sh check_batch.sh batch.txt > batch_out.txt      (lines: id kind size style cx cy angle seed)
# Needs: gcc -O3 -o sim_pat sim_pat.c; python3 gen_netlist_pat.py
one() {
  id=$1; shift
  f=/tmp/pat_$id.grey
  ref=$(python3 mkgrey.py $f $1 $2 $3 $4 $5 $6 $7)
  chip=$(./sim_pat netlist_pat.txt $f 200 200 990000 990000 500 1 1 0 $7 netlist_pat_probes.txt)
  rs=$(echo "$ref" | sed 's/^ref circle \([01]\).*/\1/'); cs=$(echo "$chip" | sed 's/^circle \(-\?[01]\).*/\1/')
  rc=$(echo "$ref" | cut -d' ' -f4-); cc=$(echo "$chip" | cut -d' ' -f3- | sed 's/ fclk=.*//')
  same=no; [ "$rc" = "$cc" ] && same=yes
  echo "$id $1 $2 $3 angle=$6 ref=$rs chip=$cs counts_identical=$same"
  rm -f $f
}
[ "$1" = "--one" ] && { shift; one "$@"; exit; }
xargs -P2 -L1 sh "$0" --one < "$1"
