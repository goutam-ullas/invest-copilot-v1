"""Strict architecture-only validator for the PIT v12 trust protocol.

The complete contract body is duplicated as a frozen executable structural
constant. Artifact hash rebinding cannot weaken a semantic field without also
changing this reviewed validator bundle.
"""

from __future__ import annotations

import base64
import hashlib
import json
import zlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-v12-external-trust-protocol-contract-2026-08-08.json"
)
SEMANTIC_DOMAIN = b"PIT_V12_SEMANTIC_CONTRACT_V1_NUL"
SEMANTIC_SHA256 = "8c8d37f40a9ccdd686e4b276b5fd6a90cf642cef03d8f9dec2530331569fb127"
MAX_SAFE_INTEGER = 9_007_199_254_740_991
EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v12_external_trust_protocol_contract",
    "contract_version": "stage3-pit-external-trust-protocol:v12-architecture-candidate",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "research_profile_id": "account_independent_v1",
    "status": "results_blind_architecture_only_successor_withheld_pending_independent_review_implementation_deployment_attestation_and_owner_acceptance",
    "purpose": "close_all_exact_v11_review_findings_without_creating_a_service_or_opening_data_model_or_investment_authority",
}
EXPECTED_BINDING = {
    "pit_v11_independent_review": {
        "path": "docs/fund/stage3-pit-v11-external-trust-protocol-independent-review-2026-08-08.json",
        "sha256": "c50bdd1b141fc769e030fefb938d36e2ed32e0f9408a7c74012ac02ab069ec6b",
        "role": "binding_rejection_and_exact_seven_finding_v12_remediation",
    }
}
EXPECTED_SEMANTIC_HASH = {
    "algorithm": "SHA-256",
    "canonicalization": "RFC8785_JCS_UTF8",
    "domain": "PIT_V12_SEMANTIC_CONTRACT_V1_NUL",
    "input": "domain_UTF8_bytes_followed_by_RFC8785_canonical_contract_body_bytes",
    "value": SEMANTIC_SHA256,
}
TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {"bindings", "semantic_hash", "contract_body"}
CLOSED_AUTHORITY_KEYS = {
    "architecture_contract_accepted", "external_service_deployment_authorized",
    "production_service_authorized", "production_data_consumption_authorized",
    "source_value_fetch_authorized", "predictor_value_access_authorized",
    "outcome_value_access_authorized", "feature_or_model_admission_authorized",
    "model_specification_authorized", "calibration_authorized",
    "backtest_authorized", "live_prediction_authorized", "allocation_authorized",
    "capital_deployment_authorized", "orders_authorized", "trades_authorized",
}
FALSE_GATE_KEYS = {
    "independent_v12_review_passed", "bundle_hash_closed", "service_implemented",
    "database_schema_implemented", "deployment_attested", "key_ceremony_attested",
    "penetration_test_passed", "owner_acceptance_recorded",
}
EXPECTED_CONTRACT_BODY_B85 = 'c-rkfYjfPjk$*+CpW-^w5%sdPS63;TS}ROsN+GG7A5l$Vv9nx6SOCF;6z$`GzwVw_&jZ+{q`SmbNx32}FqlWbyQin;*ICx)o1&L_KeSRT>!Dg@?d@#->nyLUzRmJpTxVsm%KD<NMBR$+w(2*sFLD75)^)qhs$7bq6D!%2_3c(xy=dCHUeD(1tnB2$41TSKoWAd5dtE?t=m&btM3eO!k+(AI<;u42^16|;xj(b4T8Wzi{(#>4I<HGnSLN*tTI(+JvcREX%2n6YZBGL%vrdW+^0vc4R`9-nA*e4|t(v-k4~lJ5N}M&H!I0;&>tL3!u57g``r=wmVO7gcRCO=5^{QCkitD2zTujk-qLtT$yqV4Wc93@mvux-$bzAfV%d9NxT!BzO|Ah_bE!2WNgE=()&SrUy3+Sa9_+Ylo@(;c2`qV%<U~<`x&Lhv7qR&c>$wVvpv6pQH%?#wHo38=6IAMSiz)Y3^&u!6lBU305&<)_K$j4@>dg&UO7wcjisCB!NZI^sA^Z+!8bUjD{bC+zVrvVe+-O^Gxku@Nv8@A2Z)DjGlXw}t2o10m#WuI?St$+wtGBGJffxjpawNiJ8WZcS90&5Uy@>algU2#>(mAD4r!2|dUDUEQuT0tKjJOM_!70X-rcbyF-kl;q<AK>{?f;^B41UOtdC<wrS#dZt81U4^kO*6p3w&-W!Jo^F2c{cx<9wW!*C>#uX7sSN<t^Ulthw&sbh`6cS4`rRfkSl0Z-&C?inXxWPsUF#u-ct}`#TwbBSSdy?uHe_q(XVB=ut8IoMSd&FqLSH_6tbxiQv~FzqU+mR))%Zh&tMQ(?p0CY$3xrHfC!qF!q0M8UCCa}Dr;bp*RZ?<ui0KVFbZ@C%q`?clo<%dWl^n)>I&ITer#ZdMK7wMEX|AAdzemEl(@8ZK#0$(S~O(_G7&gj43#E?p;CxKARE>{!~uz=2LQ^@!Mnpe12PamdnHOBS`g6~>m8Pe<WetjHHIqxE)^#Lx2b`!TliZRO%Fr{qRbEs3fT^(URrkPGZM@s^E1^ADx#symZgR%j6~F7hAFcOXVb|h13^f#Mhj<XR@K#EEB`S7Tn_>4Z3}u2dP3Y+>ibT>Tj0m7+}42Eleh0+E}$O-LMyYH%IKa4AX2kj(QANUByl}fCmJBqZBY$9&U!htgjX0fAKF${IexCj1^o9L>Wscr075#-Zi(p4@3y|de{g==qAZIJfLpEb(G4sYxT(%Rgm3hkY!?#rXw~7E*$S!KZ~y)d6$U^I3C}Puu03yWo4&qkvu2}oU)vXJWSmX{lcC|T$+`_93Q6q>Ripsb35*S}LDiaxZdi7}<p2(`M(tX`vO!@Z)!R;-Rbn(>I2%Co`FAJJzj^*t{OROEyu1AFIV=mlf#uC-rx$OYKYMs2puI$!2XQ9FkMO_4@4r8M`4XFgirHo*G(NsKIXy*&mLJ98AAa}ne||nXeDVJ0hwy*DK0G-3=I*QC{q1jGtKUZlN6+uR`U6-iVA}xI1N(s-MXRVBIwbB&UMaf$MYc5#qZoNUE9)EC=EyS}80X@T$B&*qgU<nWAT^&o5o#9rF5hG*i$F%(?@8$ZAacEQ_4)5s^%huKXnKdy5e%BI)^&+PBGm{3DGNkkQ{)-d^eY@D=&2**f?NPaC+r&Do?eQ-9z7DrmzRt0-{Rlm?A>b;*T^RFnu#vf`rS+TYw_2`8T&$ud^3dQF!tTa>r?#140dt)>g@RP-T8ubqGXB@D9KLVeE&WCdA>MVoTfY309|*R?1L6Hc?(^!4*qz2_7cGT=Y_aDKR&xSIX~qKpA^p#B>s4Marx%_^yK)pSp0CZczb#J=1hEhdiL`4?A4AwQ)^3hXS*ruE9%2YlV~=t-@Kx4&li7rx42-7@@4oqY~Or)u{i(hF%3HbVBX!XZW5n2Xmuzqn3~L6_~zy5D_qFLT)fVV+Su9MpB5(*v(r>K(u*d*#HZGTNPT&}cm>!!|1tfcR<*>#5nj(17w=wQ0$6d{<|`2B%Dh?^C|G={_w(`LPubxwAmP3i^FxwykDlMbNF>BTeZfcN$|!qabC|Sw)!#NCWK;u?AnGN_HPM05u+7BKfjIhmhk(x3(te2QgzR6Cn?v8h>;&*17+D!wErc9qb{cz#`ccvltr-&bhkv>N<fu=;KtO{C#XY%(MMb(qNyfA63?8hD3e}P)scAMt^`QcrlEgTuXDck#EY0A25imN9ZPtWtD?&jn<e}&{Z9QCV#EXXyzd3sG;?dJ5-#mHv;>8iNXV&5uIXLAY>J4o5&yKjZXi<u6as53=De?3%h!!v?wqTSYRGB=t7M)gW0^oxmEBr<}?Zw?!v|<D`YGu9%vKF$B#dg>VpVE}^Fn{#y(b1D9t`T|ezRfa!_VnrFX9qJhN)3$2KqUa(Y$SZ4slynsCAu6rKm~npXsWF|YZ54r8RHSqp|%gm{#6<jJ!SgVxXjL`U)HNz(br<#*1t%g(2p`7dNTbMKfDDNS-b=-aR$;IxaHe7FMl*N$3{GuaUNZ)9zA_}^n%pt!^e+AgO(wBu3VqD*$uNBwXF;4|JjqFEy;cWsuv9gAi!W}1BANXjD`(9U*nVE;>J>ZTPqg;4S~Mc0vfYz(<uw<@#DuYV2~5>lO=L(B(lCSQiRqg5&~FyH7#k54o<0^_}@20e|UZL=s*6RcZbME|M>vToKE)tHT3Jl=O~|yNdR;StSiX(@N7&FEjB6u-8<1s62`hy*0#l7l&?l=qa&WN&6Lf8ZDfW{9r-5N65bhq6pVHvaOd^Gf?IiAgFoy{81zD&Kj@t7Z4I1-01|Dj{3Z%-DY2$H>#gf|gZ_@9c<s1BM-)l{CI)<zNLvlS7e3uCi>sjqbJO;_lz{j{GhK4AXp+oJb*?46#zo^W9r_BLld_tLJ)_9Dly+UtN}_k2V0bgj(Vlz(XaUqvJg8W?DBeKo*K?rlr#QFpUE~<6C?BDv15Y&XIocIsU91q>*6THSIc;4loENLkb<%04i{RT7RfqoDs8>$kd9=YIl^*dGtEo?nHRA|zy1iQwtzx>dn~w&i2Z5<?-zPo}IFEkDT{=E#h9z)5t;vjY1#$}=8FG4iLkj?GU)&<SXVtBU;HjVl#OuHS-E*+O#4cZ7h@-C`gNEz}kV`CzL;-G8KG@`VaUszCdUf(WdSZ{CKM_BWkVP@XBc3EYF!C#|lxO)XIPld9xRKmk#XUA$XM@sOwWXrZy!ReMx$GTxg+W%Dp_{DZqaaXoP@o`RZsR^wOw6e+6n+>jWdTZA$zI2aDV7}cZyCYhg<->mOI-l`=V;zuEL%s;F|<rF9NveU54AD|dy1B5_#$Xg3IbFd6h*Kfz@sq+=ytpa(wXO+!M|C1OZyxkPBlENwGoOLC+-93Wwcd*5ydI+QCoK%#-*+Xj2{}c>>0xNZ(BFA&6Y)pmMH-OK7Lzw{Z%V3{_+|ZUQp~qH_2P1KMIDa2Z}vFrxq$ugHzBRZDCQ}`5q8=%$%o*x+8ZHACkvL(U?v+#zT5Sj}I4v577M_s%2e&=ujUP=+^@5iz+7#!MGb`bU?aX62+`^XDCYH-3wUA>KZg+BjX?j4BZSUDZ-}8FbWz|#7m*wnM~SPaunfSO?N)lld{D9ksFL|R=s5#veQT{1#bPgqkmwhp`y+D2YNQr{l?*Yw-y$H*H4sQ!rx#MRI&`C8wX*SD25A#qsh=jXE7aGN=<ssT-Im>^O>`z!3H;hO>bFqXU>i<fQ=mjA((&<k@QRMC%C^OBvC+cPej@Y-i<Y}gctUC=Y{4xV;WHb1UhVysH`dNhij-O#i1jy6J^HK<n${|gUIILz+jvjx7iT-W@Gq(KkUKc#LmzRE^v6eJz<}ieGUG`ZDO>NY@Mar8c=a|FjDfKKPzxUqQ1fnFaDV53VLYD%<CdrH$6=XO!k!r7La$PB+!_Sl)FD3A{E-xGopH}V=5e-v2f7a6-pE8T|Q<EdK+xi66r+A1BET(bcZ<i1Ng|;T4pnbqzY}Jj&9r;<DdBqme~s2dm?i$lpmu44aV6v;6hdTEwe2NMFnOrpw2@?;vSdzp%kHmg~tH=x068LmL&#MXbs_>VEkgAU@(!>b%E|%B50lvls<q%kr+&#%TaHg^AzJBr0E632v~0|tOCiCNb~nck7Aku0mnmO`{SO^auU|_nTZ5B@L4(yK*8wL7yFEw=OdD7-#C6en-PjkHXWh&RNGNa5I1GS&R+9*8BQ3X+f=7hG|I5Y*>1<+kq8RV=d&s6ETFMK0(rfFwz~pjv@1Gc7hos-?1}KV;3(|N_S)`7Onl-(6EtE@MJRixcJcXV+MUq;hqFCAM}&b`XG8_A35tqv2HaimjB?hG0xyP1?38kdmrGG$9VbYvCK-I=-*|D6=qnon;h(SoUD)0ah47EO=s^78WLSjv6E&nDhYQ`P_?izN^Hj%|*b~1O^-k?etlN5Pe++<tlCxi&W#Vlbp)|4fd15;$p-vJIpHoNyBQaUqW~2C@C%GW{#3z7>zIUKv;>!^Ganl`!{1}Br8f}!~M_VT7e6;Npjg5YkBJim3C;>6y9f*dgkL30wcWK5*F#vWXm7@1CFPUjtgodoe`-mFF+?H&<OC>P|^(_j{to+U0fhELHG+Qq9q*8f>F|^H=a>as(sh2;7TLmf{r+;K?&{@dej(aeAf;)&@hhaKqh3_fI#x@*C+j-d&C>_FCTjk>v%D%R_w>8daF0pgHui>1qMG}5Y<f1s|Fk>Ht(lb^zak4=|oKBiYJH^XxgE}$SFz&#Y=hNwaM(rpDM<Oh{q7(_ld+!30^1Kb@XQa|Re8H2<f3Rchun~jYMe~zlbczF5x*~2F5VL_Hx*g3%yyNizG-a9SO)=I!mYVCZ=(<6AUbfw_v2E1e%hIN*D&HK_8(bR&Aa0kW-gQF*lai~E*Z&-|Wo#*tq8NwThz&3SLQiY-wI8+LX3cL@(e44oNg9Y+-(OMQrG-<9RTx73u$$qNy|chavdC?6_;^<MSUNa;ub<iJQ1&+pfwp%)Wwr7Yy2nLoXTMYW$%4KU!O~+fpr2S?V!vZ4GR0pZR3jSorV>V8l1Yl3fY}0l0vUre*GkiD94$GTx(}pK3Ixb!12fFcDX}<2u6r6%U@(YBA+fC<(Ny@krW&Uy8ShYZ*`^EGlM*9L5J`jtM}&cy5qk9FJv*)DF_w4vB~z?FN)0K2Fsg}J5OK7L&4C!@kg3>Y#71Lbtetb5?mj*1@!?`7N+Hijkv5O;M1evHZoE+vAMJ|kOt)=@XO~od2-={bqBeWc+#n(=5YKo~+jty%rp4wBCbquz^jBiHL~lGPY3qsJ&pl>TY_~eG5R(!**$Z~?X!`xcDI&dIOtOtnD^0&=CWvX1(qPeB=K=*UVous|#tGo7va=FV#;J6$1P4ww=bN|=zrjYp=v*R&Hm0ru<X8=`r|Yzv0J!3tq^4lXJ5|sgZkN+D`Y*FNvYWy@Yj=uVBL$SCyo8B7PQSaloV3iph>A>5e&}<05CuuKmj>rjvdQomnSJ?QD_TtbG5NSUAA2@`{P5vj@)XCOGLwJ#@94{?Mqd(8{K9dN&yI7XQ$2XlgD+w{_A!z&a(`-5`j$QTP*khQTmk!LG%!hJ4@7JSsOLLAGuxN!mlw046hIXovPUgV5=g?rNNB;SZNrhI;;}c@1x+5fdavh_6c`b2rJ**W*Cs*9h@QiAK8v=AjlM|%JK>RzDCzNi_PvRQdx1W6hH5t?)p_*DENbi&9A{`wIsT&d6BjWxj=KcobjMb|bJu>H3?qb%5pyWEDy0N5!fQ^K<DoJ#BQS?too`r6JUfl2UX+#5xx5Cj|I{Hd^jWDf3l}GlW|gwZ74uWXg3K^F8=Xvr+fUrNV~1Mv?VB&<ov>mCIG&<$`J>9}Zri#g02s2+XG{L+qA7Lg@_vHp6OxP=IOZI6>bd66QF$`Klo9C1f+G8|FC&b|!c3i2^<%^d>hMfmLj`VV%A@{Q76ssMEsGUA8qa^8+JO9o$Zoh(X$1{ZX_|CgsRz;5wV-pIBtdlayI((NKk@7vCIs<Qs#?O><8-=>IYpwrga<>F)Pdn4*)aiiPcOiI_irEIQ+<Fhv)dWq;S29{#&p8$fA?_Q`ggmf{M^Nt%_X>}c1mQZjYqKjnAd)}2$6U=FvlZJBvA>rq>8<#&NMHl*kE^p(myR3V4uy8i5Sg(EEI#=XT%6!^CSxYB^6<c0(=qSNH0i7vM-DXSQj7hH}SSQPvK`^s}qj|m`;M)!Gm)87+?=BQ*H`--33_~iUzd-t~y~xxcpdjy(^C3f2ivF#2FH565&yXQJE13&i4wpf67+xXUPy<ddMnS2PQY2jyPOTErg7DPBT)cF-<KaG!f_wkE&yVRoqng!mNS?*Cj6iVC4wwJfK0pOB?wPdS-k=Q;AdR*mUQ%2-96cplKM*^|>EQUD{sXBNT0+3EWb*J=Hra{y_!zbTuzbU_fs}JbC!y*;Igkdh2o*!tWLL|3V^lVn2D0xHzNA5O`rGCBg6UBPV1hkCUk4G$^+34w9I~Q%oyeJ8;>d$4?wn-8y?0oigYhqw)GYmo8dqN+-O(OG*6LCZU-szt~Smq<V(tgb?aFQOfG7-;AB5;v$qPoHFzH8YV@!4}EUpLfk#ovY8Uhl7$iN-h(*<7LTXu*BFPuuG$n*O*qjbGv?MapSrJ4IZXBs%`vb#sz_7`IaJ7V#X^K%EF?r2*Uk#1u6w`B!)}v3dirdq8pm{nR7HwUP3B8bO?XnmI|Jcmd7F$q1*A_;!b=pvNIiA#*FKqf;W+|z3e@I?jr1PTOloe?9_IgNuH9%7U3|PDSTaY|e8!K{@0oZWAU`?CrzEHIDjr7YB;Y<-$AfB5siY56%EJ}K8L9BnfDFI8^L+|B@b7IKsd)c3%Qr=(PVU=6H)h8G<+~|aW1QKl?l(%yhNplPX<FYG5R8d4bxY;S$n@1mB2^_A?ZalmmJhA!Lp+0fNW&lE@o~_nJbKK754MDkD!yx!o2$TpvcjFeb`FShpV=%-s3ty3Z4Dy-0Ccq~dTuW1D%TkQzCvY5Zh+FKs>H8R6`m&b4il=%b(f2m(Mi9z=Wk9H7Z;~zuYjz)HQB1OpSQO3A#b-v`j9k}Y9Cnu!BW0EK7GA-DZV>BJAQqS)c|G7FEdRWe%*Jf=ZnkpACJF%y_lTtdw(}WvtPPekE^&-dDW6Cei+QjMH58sgkPr!q{Rm@vd1R)&Yj8<!?=D_Qj+#jw87(VunEPdov9$G*wy1XSI|obyFmcR_NGAh9}9U^^2Sa}<pKeJ(^HzA-(4^@7UV*$V(P(b)>oz1XmJJ~Mos7%9_S)xCAqoKY2S%dDNUO`=gE(v3JM=no!r*sovtL+{<7uOyIwY3SV>#hvR!5u71Ll`h>w-kg+43(%8;_EjwjQBK_|>~frD)`XiRG&GtP@aK(d00J4{g4^@pK}4-6Y=>TSHy3Bb}6m*k~wOyxAd%JH`sSVTcB!v-^{h`HBWBJQC}H)9PEi$_)L-AqK0lW-j9xQEPM0-dW%YYatS4^UZ~-h}?=dz3m?#f1|=(TN>$WYN}?O)|-vv<NCk?I_v9DLo>xQgFl~L{8iscq$<ws5~+IUK=tTM}Y<$m#@h}A)b~4Ky5Ty6cTKWe1i!M6wK8Yy66q9+Y`6m@_a$7K@jMKk(`;3QsX6!l^5Zw;%%ap&^CB-5f)jWu>gO^J2C%}swsT>B+!irU^SHJ;s;|F?YE=}yo~GXk)^SH{lvOb6=L|JR>hi}={{K5|Ls!tVhvU<XBQfbxtGEM8f&PDk@jeBC}b`!OO(}Ze8exbT2I^G-)Nk!|1$-by^%O>47)eK32OX=g?wpRR3;pGhO)JW^S%^$U#g4r)NcY!JKca?%lg-6sY$2Id-+?!*gne%GBiwXh>7^)#aT87lP>I<sU17tRCG0Z$$Hi1K1F81WI}tk=QTXdl~dy>uaoYh$+WUgL7Z<i;#5*aU6>y)Je~9^T~dv99I2lm2?(PYdb?KT1sadhKNUWf+T4Ptvurg415E3!$g1{iZCwpsYJ1sUXr>w)&&>K``dS+1HJNK-7*x8lR#lcelZZj!Q1w$dU|pT?mZYpLMQ_ke^}p$yl$TP(igVKmEWITY_<t^bp${NTWrdij7@z@M%pQ}Dg{%GM;1gS`HB}%+Wm<xInYi>P>!?>hQ-{ehm3X5)?l{{?#WCX&enBNYmCthPF0L~1MS~vGEsH-;{S5?oS!`*qvx#`rRlioDUav~_4c&PVUt?q)(V=2nFsA;oNk-Dw>@Df4ubB&n@(mRm;#5)7aCgbxe55PA%7#T4Rz-&c>sYcd^$gk8zkkY)1-jXp&d<3EWvm9`j@?$L-q7nORXA}Pk;^1Hy@*(1YtiRl6-=~PashHf9XkIHuQxLT%jt{JRApd`ALs#?6Dy{B^*F!YBW*{0+r`lGB;wb5Lk&s$KI7hNvc7V@&oK9&;4DF@M&+slv963f4dTwRx{?HLTRVABH|oN^A5?Cz;L&=N7~at@Qw-KuUN+U;oVZnF#?N1CapEX3oSxr=E*wz_eTK3<BTs1?aPp9XT)G095L$lg-JV0dL&4ifqCIT9ctdXog%g3vJy5dE>gXE~LONE=>vh;`3%v3ZdYhtEw;V);?#(3$Znp>(HUbU9fezS|ZBnUw4@}|q;2`oYY}j+jSy>*^5IcB^@BLAb5J2w0_`pj12PRGp(i;QS>K05r3#!nM0m}v}Zi~sfvz}73f*OpkvM?s1z5te8T1qC2uB?v=X{eHSirTwJN%8wPd3xWl%UE-X@{QC@r!Su9^i`Xwy7_pq9X12o`I_$UQy1SQK5^G~;(z?k&t&5oub^w~y|9TkL1lTST#fPM-(-8|CEwD9n-15rn6S&VFm?@cm6Gs9&#g=(#ll^OMh0i6A9~anJX9OBHZK6*SaEC~_=3|sWd?HMQP?_V5hmYxUomQQkG#y2Dr>q8*6@2z^|=eXFHKuH%7F`Nc^ZAdm8){L*j<(^ADrYsBLBh_&qqJ@w#qkcUEwgc^pjX4k2h%H;{7a0!j<@MFj&^uT$n2nwPT%Qh8);SSNuK|7jDzLep;reJ2us|kLq$wyaYifn^zxH&?PX6fr61O@K4&*FzyeydVMW$n;&SQ+qg@V!K9~@B~ujD<QW+onkt|co#$b-o$;G(GiY&StY{Ar@M33GRXQbu!ayj4M=e~#tbr#5?F-nuCzQ<|T!9q310CJey2B+vTUV&orehG}Xms-qHLgz2E*9sP)QJj&am`=1sveZm!_K$T4V3oOv6if(-x&%!bs1BtUKz#PQ_Ssc;>eGiZ0LBt#wII!W~A%Mhxd!=YhA8L9-*Vyl3vjliYUUlX|qP{W8$3*hj|THR7ubpp8Sf^`3#-3kc;$v6B{H!klg|=9)%@;_vT!@d;9YEa$&KhA|-rj9@@fky(EtdclD@>LAg{8w83Ept&d4_DW^56jZ>uE6XpHNKnAH~6`d5Bu`|E=I$A!0cLQFqU8|x4YNwdd1sBnLX3ja~!77wh0O<#YhaY6xKu{9>K~X)x*QmS82kw552YlliZ<mg)(RI7YbF(mZy~xos(&}U(TD_N-c=>PZ-Lev%If0RkF$wH*di?tICmpR!B^$XdV|`5^7t<z90jw>P_M=Ip6H!@bj2Cr&n81LRCkQaF>hA7;0eDd%nE'
EXPECTED_CONTRACT_BODY = json.loads(
    zlib.decompress(base64.b85decode(EXPECTED_CONTRACT_BODY_B85)).decode("ascii")
)


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def semantic_hash(body: Any) -> str:
    return hashlib.sha256(SEMANTIC_DOMAIN + canonical_bytes(body)).hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"PIT v12 {message}")


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _exact(actual: Any, expected: Any, label: str) -> None:
    _require(_strict_equal(actual, expected), f"{label} differs")


def _validate_json_domain(value: Any, path: str = "contract_body") -> None:
    if value is None or isinstance(value, (str, bool)):
        return
    if type(value) is int:
        _require(0 <= value <= MAX_SAFE_INTEGER, f"unsafe integer at {path}")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_domain(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        _require(all(isinstance(key, str) for key in value), f"non-string key at {path}")
        for key, item in value.items():
            _validate_json_domain(item, f"{path}.{key}")
        return
    raise ValueError(f"PIT v12 unsupported JSON type at {path}")


def _validate_binding(bindings: Any, repo_root: Path) -> None:
    _exact(bindings, EXPECTED_BINDING, "v11 review binding")
    binding = EXPECTED_BINDING["pit_v11_independent_review"]
    relative = Path(binding["path"])
    path = repo_root / relative
    root = repo_root.resolve()
    _require(
        not relative.is_absolute()
        and ".." not in relative.parts
        and not path.is_symlink()
        and path.is_file()
        and root in path.resolve().parents
        and hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"],
        "bound v11 review is missing or changed",
    )


def _validate_security_invariants(body: Mapping[str, Any]) -> None:
    crypto = body["canonicalization_and_cryptography"]
    _exact(crypto["json_safe_integer"], "JSON_integer_only_in_range_0_through_9007199254740991", "safe integer rule")
    _require(crypto["artifact_semantic_hash_is_integrity_evidence_not_a_substitute_for_independent_semantic_validation"] is True, "hash substituted for semantic validation")
    _require("EXPECTED_CONTRACT_BODY" in crypto["semantic_acceptance"], "frozen semantic validator absent")

    schemas = body["exact_schemas"]
    required = {
        "logical_request", "attempt_envelope", "historical_exception_binding",
        "result_object", "result_reference", "precommit_envelope", "commit_receipt",
        "observational_response", "observation_receipt", "pre_digest_rejection",
        "pre_digest_rejection_receipt", "audit_event", "client_trust_registry",
        "service_key_registry", "historical_exception", "exception_status_registry",
    }
    _exact(set(schemas), required, "exact schema registry")
    for name, schema in schemas.items():
        _require("exact_fields" in schema and "field_types" in schema, f"{name} schema is incomplete")
        _exact(set(schema["field_types"]), set(schema["exact_fields"]), f"{name} field types")

    substrate = body["transactional_substrate_and_audit"]
    _exact(substrate["sole_authoritative_substrate"], "single_PostgreSQL_16_or_later_database_cluster_and_database", "transactional substrate")
    _exact(substrate["transaction_isolation"], "SERIALIZABLE", "transaction isolation")
    _require(substrate["partial_cross_store_commit_possible"] is False, "cross-store partial commit opened")
    _require("every_authoritative_state_change" in substrate["single_transaction_rule"], "single transaction rule weakened")
    _require("exact_audit_event" in schemas["audit_event"]["digest_rule"], "audit digest rule weakened")
    _exact(schemas["audit_event"]["genesis_previous_digest"], "64_lowercase_hex_zero_characters", "audit genesis")

    machine = body["idempotency_and_observational_state_machine"]
    _exact(machine["states"], ["ABSENT", "PROCESSING", "COMMITTED", "FAILED_RETRYABLE", "FAILED_FINAL"], "state registry")
    _require(len(machine["transition_table"]) == 11, "transition table differs")
    _require(len(machine["final_transitions"]) == 3, "final transition table differs")
    _require("does_not_change_main_state" in machine["observation_transaction"], "observation mutates main state")
    _require("exact_stored" in machine["observation_replay"], "observation replay differs")

    trust_fields = set(schemas["client_trust_registry"]["exact_fields"])
    _require({"approved_audit_keys", "minimum_audit_key_epoch", "approved_service_registry_offline_roots", "minimum_service_registry_root_epoch"} <= trust_fields, "client audit or offline root pins absent")
    _require("current_nonrevoked_client_trust_registry_pin" in schemas["service_key_registry"]["verification_rule"], "offline root verification differs")

    result_fields = set(schemas["result_object"]["exact_fields"])
    precommit_fields = set(schemas["precommit_envelope"]["exact_fields"])
    receipt_fields = set(schemas["commit_receipt"]["exact_fields"])
    _require("historical_exception_binding" in result_fields, "result exception identity absent")
    _require("historical_exception_binding_digest" in precommit_fields & receipt_fields, "signed exception binding absent")
    exception_binding = body["result_exception_and_revocation_binding"]
    _require(len(exception_binding["cross_artifact_equalities"]) == 5, "exception equalities differ")
    _require("rejects_result" in exception_binding["later_revocation"], "later revocation is not client enforced")

    invalid = body["pre_digest_invalid_request_path"]
    _require(invalid["no_idempotency_or_nonce_state_created"] is True, "pre-digest path creates request state")
    _require(invalid["never_returns_result_object_observational_response_or_fabricated_logical_digest"] is True, "pre-digest path fabricates request semantics")
    forbidden = set(schemas["pre_digest_rejection"]["forbidden_fields"])
    _require({"logical_request_digest", "idempotency_key", "result_reference"} <= forbidden, "pre-digest forbidden fields differ")

    gates = body["deployment_and_review_gates"]
    _exact(set(gates) - {"required_before_any_service_or_value_authority"}, FALSE_GATE_KEYS, "deployment gate fields")
    _require(all(gates[key] is False for key in FALSE_GATE_KEYS), "deployment gate opened")
    _require(all(value is False for value in body["results_blind_boundary"].values()), "results-blind boundary opened")
    authority = body["authority"]
    _exact(set(authority), CLOSED_AUTHORITY_KEYS | {"architecture_contract_complete"}, "authority fields")
    _require(authority["architecture_contract_complete"] is True, "architecture contract incomplete")
    _require(all(authority[key] is False for key in CLOSED_AUTHORITY_KEYS), "authority opened")


def validate_pit_v12_external_trust_contract(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "payload is not a mapping")
    _exact(set(payload), TOP_LEVEL_FIELDS, "top-level fields")
    _exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_binding(payload["bindings"], repo_root)
    _exact(payload["semantic_hash"], EXPECTED_SEMANTIC_HASH, "semantic hash declaration")
    _validate_json_domain(payload["contract_body"])
    _require(semantic_hash(payload["contract_body"]) == SEMANTIC_SHA256, "semantic digest differs")
    _exact(payload["contract_body"], EXPECTED_CONTRACT_BODY, "frozen executable contract body")
    _validate_security_invariants(payload["contract_body"])
    return {
        "valid": True,
        "status": "withheld_results_blind_architecture_only_v12_contract",
        "v11_review_bound": True,
        "complete_structural_semantic_validation": True,
        "service_implemented": False,
        "deployment_attested": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v12_external_trust_contract(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v12_external_trust_contract(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )
