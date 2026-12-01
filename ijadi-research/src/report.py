# Report sections for the Ijadi agent content bank. Idea numbers refer to ideas.txt row order (1-based).
TITLE = "Insurance Agent Content Bank 2027"
AS_OF = "2026-12-01"
WINDOW = "Dec 2026 - Nov 2027 (\"year\" content targets 2027)"

METHOD = [
 "Four research tracks ran Nov 30 - Dec 1, 2026: agent communities (Reddit r/InsuranceAgent via a Reddit data API: scores, comment counts and post dates observed Dec 1, 2026), industry media and research, compliance status, and search demand plus creator formats.",
 "Verification labels on every source: R = Reddit post pulled with its date/score; Rs = Reddit thread found in a search index, date estimated from the post-ID sequence; P = publisher's own URL seen in search, page not opened; S = secondary only (trade press, aggregator or vendor); O = older than 12 months or pre-2025 rule, kept only because it is still the current rule or the only study available.",
 "Not available this run: Google autocomplete and keyword volumes (endpoint blocked by the network proxy), Facebook groups and LinkedIn comments (login-walled), and primary pages for most trade publications (blocked or out of scrape credits). Demand scores therefore lean on Reddit engagement, ranking search results and news timing, not search volume.",
 "Demand score (1-10): 10 = several high-engagement agent threads (90+ upvotes or 100+ comments) AND visible search demand AND a dated trigger in the next 60 days; 7-8 = two of those; 5-6 = one. It ranks relative demand inside this bank, not absolute traffic.",
]

# (id, problem, frequency, intensity, evidence keys, who feels it most)
PAINS = [
 ("P1","Lead quality: shared, recycled and junk internet leads","High (5 threads, vendor price data)","High: 'I'm losing my mind'","rd_garbage rd_recycled rd_150 fe_leads","New agents; life, FE and P&C lead buyers"),
 ("P2","Leads and clients don't pick up (spam labels, call screening)","High","High","forum_pickup hiya rd_ghosted brandcid","Everyone who dials"),
 ("P3","Slow or one-and-done follow-up ('leads nobody called twice')","High","Medium (agents blame leads, not process)","rd_150 rd_followup jdp_shop hbr velocify","New and established producers"),
 ("P4","Missed calls after hours and during appointments","Medium","High for owners (lost commercial leads)","rd_vr rd_830 jdp_shop","Small agency owners, solo producers"),
 ("P5","Rate-increase anger at renewal and the requote treadmill","High (4 threads, 300+ comments)","Very high: '20 of my 40 hours' requoting","rd_angry rd_noclaims rd_scam rd_morale amb_ho","P&C producers and CSRs"),
 ("P6","Staff burnout and CSR turnover","Medium","Very high: 'never seen staff morale this bad'","rd_morale rd_angry","Agency owners"),
 ("P7","Personal burnout and first-year failure","High","High: 'mental breakdown at my desk'","rd_burnt rd_quit rd_hardest rd_aepburn attrition","New agents; Medicare agents after AEP"),
 ("P8","Captive compensation cuts and contract rewrites","High (6 threads, 600+ comments)","Very high","sf_npr sf_slow rd_sf19k rd_sfcomp rd_allstate rd_farmers rd_sfsink","State Farm, Allstate, Farmers agents and staff"),
 ("P9","Low early income on commission-only pay","Medium","High","rd_firstsale rd_lifenot rd_quit bls","New life and FE agents"),
 ("P10","Predatory recruiting and MLM-style life agencies","Medium (3 threads, 230+ comments)","High","rd_scheme rd_bankers rd_boss","New life agents"),
 ("P11","Medicare Advantage plan exits and zero-commission plans","High (AEP 2027 news cycle)","High","fortune_ma aetna_comm cms_ma27","Medicare agents"),
 ("P12","Medicare rule churn (SOA, TPMO disclaimer, call recording)","Medium","Medium","cms_cy27","Medicare agents and FMOs"),
 ("P13","ACA subsidy cliff and broker enforcement","Medium","High","kff_enr kff_aca27 cms_aca rd_aca","Health/ACA agents"),
 ("P14","TCPA, texting and state-law confusion","Medium (search + law-firm coverage)","High (lawsuit fear)","fcc2667 imc states quiet steidinger rd_spam","Anyone running outbound"),
 ("P15","Homeowners non-renewals and carrier appetite shifts","Medium","High in CA/FL","rd_morale cafair ca_es citizens","P&C agents in CAT states"),
 ("P16","Soft commercial market and slowing organic growth","Medium","Medium","ciab marsh reagan","Commercial producers, agency owners"),
 ("P17","Service and admin work crowding out selling","High","High","rd_angry rd_grown lmgs rd_830","Established producers, CSRs"),
 ("P18","Want to use AI, don't know how (no policy, no training)","High (3 surveys)","Medium","aus lmgs act","Agency owners"),
 ("P19","AI skepticism and vendor noise","Medium","Medium","rd_techbros jdp_digital","Experienced agents"),
 ("P20","Invisible in AI search (ChatGPT recommends competitors)","Emerging (1 thread + carrier launches)","High for owners who notice","rd_chatgpt insurify plymouth","Agency owners, commercial brokers"),
 ("P21","Stalls and objections ('think about it', 'insurance is a scam')","High (threads + search)","Medium","rd_think rd_scam obj_search","All producers"),
 ("P22","E&O and lawsuit fear (IUL, commercial gaps, AI)","Medium","High","rd_iul rd_lawsuit fenwick","Life and commercial producers"),
 ("P23","Client education gap (deductibles, 'grown adults')","High (top-engagement humor threads)","Medium","rd_grown rd_deduct rd_conjure","P&C service teams"),
 ("P24","Tech stack friction (CRM, AMS, dialer choice)","Medium (search demand)","Medium","crm_search","Owners choosing tools"),
 ("P25","Retention leak (first-year clients, constant shopping)","Medium","High (silent)","lexis pia_ret switch","Agency owners"),
]

DESIRES = [
 ("D1","Leads that actually answer, and more first conversations","High","rd_150 rd_ghosted jdp_shop"),
 ("D2","Booked appointments without chasing","High","rd_followup rd_vr"),
 ("D3","Predictable income when renewal pay is shrinking","High","rd_sf19k rd_farmers sf_npr"),
 ("D4","Time back from service and admin","High","rd_angry lmgs"),
 ("D5","Outbound that won't get them sued","Medium","fcc2667 states quiet"),
 ("D6","Keep the book through rate spikes","High","lexis pia_ret rd_angry"),
 ("D7","Go independent and own the book","High","rd_sf19k bigi_captive allstate_ia"),
 ("D8","First sales fast (new agents)","High","rd_firstsale rd_passed lead_search"),
 ("D9","Practical AI that works on Monday","High","aus lmgs prompt_search"),
 ("D10","Be found: Google, reviews, AI assistants","Medium","seo_search rd_chatgpt"),
 ("D11","Referrals and organic lead flow","Medium","rd_garbage pia_ret"),
 ("D12","Scripts that sound human","High","rd_think duford obj_search"),
 ("D13","Hire and keep good CSRs","Medium","rd_morale aus"),
 ("D14","Grow agency value or exit well","Medium","marshberry optis"),
 ("D15","Respect, sanity and work-life balance","High","rd_hardest rd_burnt rd_sfmember"),
]

TRENDS = [
 ("FCC's new consent-revocation rule took effect Nov 25, 2026", "FCC 26-67 lets callers designate an opt-out method but requires naming alternatives in every telemarketing text; 10-business-day limit stays.", "fcc2667"),
 ("Medicare AEP 2027 disruption (AEP ends Dec 7)", "UHC and Humana ending MA plans for ~1M members; Aetna pays no commission on 123 plans in 33 states; 48-hour SOA wait removed for 2027.", "fortune_ma aetna_comm cms_cy27"),
 ("Captive compensation overhaul", "State Farm moved 19,000 agents to one contract (May 2026, partly slowed in June); agents report Allstate and Farmers moving the same way. Highest-comment topic on r/InsuranceAgent this year.", "sf_npr sf_slow rd_sfcomp rd_sf19k rd_farmers"),
 ("AI adoption outrunning AI governance", "AI use in independent agencies rose from 15% (2024) to 46%; only 18% have an AI policy; E&O carriers adding AI exclusions.", "aus lmgs fenwick"),
 ("Insurance shopping moves into ChatGPT", "Insurify (Feb), Plymouth Rock (Aug) quote inside ChatGPT; an agent nearly lost a 12-year client to an AI recommendation.", "insurify plymouth rd_chatgpt"),
 ("Retention under constant shopping", "47.2% of auto policies shopped in 12 months; first-year policyholders are 40% of lost policies; personal-auto pricing slowing into 2027.", "lexis spauto switch"),
 ("ACA after the subsidy cliff", "Effectuated enrollment down ~13% in 2026; 2027 benchmark premiums +13%; CMS cancelled ~315,000 unauthorized enrollments; HealthCare.gov OE ends Dec 15.", "kff_enr kff_aca27 cms_aca aca_oe"),
 ("Homeowners: calmer nationally, still a crisis in CA/FL", "Approved increases slowed to 4.3% (H1 2026); CA FAIR Plan +29.1%; CA homeowners now 15% E&S; Florida Citizens under 300K policies.", "amb_ho cafair ca_es citizens"),
 ("Soft commercial market, slower agency growth", "U.S. property -10% while commercial auto +6.7%; broker organic growth fell five straight quarters; agency M&A at an eight-year low.", "marsh ciab reagan optis"),
 ("The pickup problem", "Agents report phone pickups at an all-time low; state texting laws (VA, PA, TX) and quiet-hours suits raise the cost of brute-force dialing.", "forum_pickup states quiet rd_spam"),
]

PLATFORMS = [
 ("LinkedIn", "Document/carousel posts lead engagement (Socialinsider 2026: 7.00% for documents vs 5.30% single image). Best for owners, commercial producers, compliance and market explainers, hot takes.", "si_li"),
 ("Facebook", "Lowest page engagement of any platform (0.15%), but Medicare and final-expense agents gather in groups. Use groups for checklists and AEP/OEP content; treat pages as distribution, not community.", "si_all fb_groups"),
 ("Instagram", "Carousels slightly beat Reels on engagement; Reels drive the most comments. Best for scripts, myths, humor and client-shareable explainers.", "si_ig"),
 ("YouTube", "The proven agent-training channel: the largest agent creator gets ~83% of views from long-form; an AI-tool video (~890K views) is his biggest recent outlier. Shorts are for discovery (86.5% reach 1K views).", "cody duford vidiq tubefilter"),
 ("TikTok", "Highest raw engagement (3.70%). Agent-side content there is mostly income and day-in-the-life, which doubles as recruiting. Use for humor and new-agent content only.", "si_all"),
 ("Blog / SEO", "Agent-side search results are dominated by vendor listicles (CRM, AI tools, dialers, prompts). Compliance answers rank on law-firm pages, leaving room for plain-English agent guides with a 2027 date.", "crm_search prompt_search"),
 ("Reddit (listening, not posting)", "In r/InsuranceAgent's top 50 posts of the year: licensing wins, first sales, customer-absurdity humor and captive pay news. Vendor posts get called out ('tech bros should stay far away').", "rd_passed rd_techbros"),
]

# (idea number, why: demand x ease x brand fit)
TOP20 = [
 (58, "Rule effective Nov 25; almost no agent-friendly explainer; core to Ijadi's compliance positioning."),
 (92, "AEP ends Dec 7: needs to ship this week; high search demand for AEP checklists."),
 (44, "Score-10 objection; one-shot reel/carousel; evergreen."),
 (1, "Directly answers the most-repeated lead complaint; natural follow-up tie-in."),
 (3, "Emotional, high-engagement pain (rate anger); fast to make as a carousel."),
 (122, "Gated lead magnet that pairs with #58; strong brand fit."),
 (70, "Peak-news timing; Medicare groups share explainers."),
 (8, "Proven engagement (95 pts) in a short format."),
 (141, "Most-commented topic of the year; neutral explainer builds trust with captives."),
 (138, "New, unowned problem with a real agent story (#132) behind it."),
 (100, "Fresh LexisNexis stat (Nov 12) plus a practical plan."),
 (30, "Prompt packs are a top AI search; easy to produce and gate."),
 (87, "High-share content for new agents; zero brand risk."),
 (116, "Debate starter on the year's biggest tech theme; positions Ijadi as 'AI that supports agents'."),
 (4, "Ijadi's core use case told as an agent story, not an ad."),
 (105, "Retention timing: Jan 1 renewals; pairs with #123 swipe file."),
 (60, "Explains why AI-voice consent matters; credibility for the product category."),
 (120, "Tool format that gets saved; flips the lead debate to cost per sale."),
 (61, "Medicare rule change many agent pages still describe wrongly."),
 (126, "Cheap, proven humor format (95 pts) that grows reach between heavier posts."),
]

MAGNETS = [
 ("TCPA-Safe Outreach Kit (Nov 2026 rules)", "1-page checklist + term cheat sheet + opt-out language examples, built from #122, #26 and #58. Legal review before release.", "fcc2667 imc states quiet dncfee"),
 ("Renewal Increase Toolkit", "10 email/text templates + 10 AI prompts + price-objection script (#123, #30, #45).", "rd_angry amb_ho"),
 ("Speed-to-Lead Call Flow", "Minute-0 to day-30 cadence template + lead-source scorecard (#121, #120, #37).", "rd_150 rd_followup"),
 ("Agency AI Starter Pack", "1-page AI policy template + 12-task automation ranking + 25 prompts (#125, #83, #35).", "lmgs act aus"),
 ("2027 Agent Glossary", "25 new terms across AI, compliance, Medicare and market language (#24, #25, #27).", "aus cms_cy27"),
]

SERIES = [
 ("Myth Monday", "One agent or client myth, with the source that busts it. Draw from ideas #8-#15 and #9.", "LinkedIn + Instagram carousel"),
 ("Script Tuesday", "One objection, one script, one example. #44-#50 and reader-submitted objections.", "Instagram Reel, YouTube Short"),
 ("Compliance Clock", "Biweekly 'what changed and what to do' (TCPA, CMS, state laws), legally reviewed. #58-#66.", "LinkedIn document + blog"),
 ("Stat Friday", "One sourced number, one sentence on what it means for agents. #106-#112.", "LinkedIn single image, Facebook"),
 ("Front Desk Diaries", "'Only agents understand' humor and real (anonymized) agency stories. #126-#131.", "Instagram, Facebook, TikTok"),
]

# (date, theme, LinkedIn, Facebook, Instagram, YouTube, Blog) - cells hold idea numbers or short notes
CALENDAR = [
 ("Wed Dec 2","New FCC opt-out rule","#58 carousel","#58 short post","-","-","#58 article"),
 ("Thu Dec 3","AEP final week","#70 explainer","#92 checklist (groups)","#126 meme","#70 video","-"),
 ("Fri Dec 4","Stat Friday","#106 stat","#9 client explainer","#9 carousel","-","-"),
 ("Sat Dec 5","Front Desk Diaries","-","#127 meme","#127 meme","-","-"),
 ("Sun Dec 6","Community","-","#129 'I passed' repost","-","-","-"),
 ("Mon Dec 7","Myth Monday / AEP ends","#14 myth","#92 checklist (groups)","#8 reel","-","#92 post-AEP checklist"),
 ("Tue Dec 8","Script Tuesday","#44 carousel","#44 post","#44 reel","#44 Short","-"),
 ("Wed Dec 9","Follow-up week","#1 carousel","-","#1 carousel","#37 playbook video","#37 playbook + #121 magnet"),
 ("Thu Dec 10","Compliance Clock","#59 long post","#46 opener","-","-","#26 TCPA terms"),
 ("Fri Dec 11","Stat Friday","#108 stat","#4 reel","#4 reel","-","-"),
 ("Sat Dec 12","Front Desk Diaries","-","#130 bingo","#130 bingo","-","-"),
 ("Sun Dec 13","Story","-","#134 first-sale story","-","-","-"),
 ("Mon Dec 14","Myth Monday","#116 hot take","-","#12 carousel","#12 video","-"),
 ("Tue Dec 15","Script Tuesday / ACA deadline","#45 script","#94 ACA last call","#45 reel","#45 video","-"),
 ("Wed Dec 16","Captive shake-up","#114 hot take","-","-","#90 cash-flow video","#141 State Farm explainer"),
 ("Thu Dec 17","AI calling and the law","#60 post","#63 recording tip","-","-","#60 article"),
 ("Fri Dec 18","Stat Friday","#107 stat","-","#25 AI terms carousel","-","-"),
 ("Sat Dec 19","Front Desk Diaries","-","#126 meme","#126 meme","-","-"),
 ("Sun Dec 20","Holiday phones","-","#96 holiday coverage","-","-","-"),
 ("Mon Dec 21","Myth Monday","#87 red flags","-","#87 reel","#13 video","-"),
 ("Tue Dec 22","Script Tuesday","#3 rate-triage post","#47 rebuttals","#47 carousel","-","#3 triage system"),
 ("Wed Dec 23","Answer first","#115 hot take","#96 reminder","#4 reel (repost)","-","-"),
 ("Thu Dec 24","Light day","-","#82 day-in-the-life","#82 reel","-","-"),
 ("Fri Dec 25","Off","-","-","-","-","-"),
 ("Sat Dec 26","Story","#132 ChatGPT story","#132 story","-","-","-"),
 ("Sun Dec 27","Off","-","-","-","-","-"),
 ("Mon Dec 28","Myth Monday / Jan renewals","#105 pre-renewal post","#9 explainer (repost)","#9 carousel","-","-"),
 ("Tue Dec 29","Renewal toolkit launch","#30 prompts + magnet","-","#30 carousel","#31 prompts video","#123 swipe file"),
 ("Wed Dec 30","AI search","#138 audit","-","-","#73 ChatGPT quoting video","#138 audit guide"),
 ("Thu Dec 31","2027 planning / OEP starts tomorrow","#99 1-page plan","#93 OEP plan (groups)","#17 year-one mistakes","-","#99 template"),
]

GAPS = [
 ("Compliance-first AI calling, explained for agents", "Law firms cover FCC 24-17, FCC 26-67 and state AI-disclosure laws for lawyers; AI-voice vendors publish 'best AI receptionist' listicles that skip consent entirely. Nobody gives agents a plain-English 'can I use AI to call my leads?' series. Ijadi already sells on TCPA/FCC compliance, so it can own this with legal review.", "fcc2417 fcc2667 ai_state crm_search"),
 ("Renewal-season operations, not just new-business sales", "The biggest agent creators (Askins, Duford) teach dialing and closing. The loudest 2026 pain on r/InsuranceAgent was the opposite: staff burning out on rate-increase calls and requotes. Retention ops (triage, proactive outreach, CSR protection) is largely uncovered.", "cody duford rd_angry rd_morale"),
 ("AI-search visibility for local agencies", "Carriers and comparison sites now quote inside ChatGPT, and an agent posted about nearly losing a 12-year client to an AI recommendation. Search results for this topic return generic SEO agencies, not insurance-specific guidance.", "insurify plymouth rd_chatgpt"),
]

ASSUMPTIONS = [
 ("Demand scores reflect real search demand", "Autocomplete and keyword volumes were blocked, so scores rest on Reddit engagement, which skews toward newer life/FE and P&C agents and under-represents agency owners, commercial producers and Medicare specialists (who live in Facebook groups and LinkedIn). Check the top 20 against Google Keyword Planner or Semrush before committing budget."),
 ("Market and compliance figures are accurate as stated", "Most trade-press and regulator pages could not be opened; figures come from search-result text and secondary reports. FCC 26-67's exact scope, CMS CY2027 details (6-year recording retention, disclaimer wording), Aetna's commission freeze and State Farm's 9% figure are the most likely to need correction. Every Y-flagged idea needs a primary-source check and legal review."),
 ("Platform format benchmarks transfer to insurance agents", "Format guidance comes from cross-industry benchmarks (Socialinsider, vidIQ, Metricool) and two YouTube creators. There is no verified engagement data for LinkedIn or Facebook-group content aimed at agents specifically, so the platform mix should be tested in the first 30 days."),
]
