# PineScope live demo

Allow about four minutes. Faizan can introduce the database and explain the graph. Pulkit can run the application and walk through the alerts.

## Before presenting

Keep the Pinecone Browser, [Catalog Demo](http://127.0.0.1:8768/) and [PineScope](http://127.0.0.1:8765/) open. Tile the two local pages side by side if possible. In PineScope select **Live monitor** and check for **Live**, **catalog-demo**, 56 prior events and a loaded review policy. Write down Searches and Flagged. Keep the existing session running. Reset removes its registration, history and policy.

Prepare the masked key field privately using a read-only Pinecone key. Keep the key manager, clipboard and API keys page off screen. Use only the fictional demo namespace. Each batch consumes read units.

## 1. Show the data · 30 seconds

In Pinecone open **vector-analytics → Browser**. Show the record count and the help namespace. In the rehearsal the index had 98 records across three namespaces. Point to a result such as **r031**, its embedding **[1, 1, 3, 4]**, the text **Internal guide** and visibility **private**.

> These are fictional documents stored in a real Pinecone index. The embedding is what we search by. The ID lets us match an application result to a stored document. Can we tell who retrieved these documents and whether that was unusual?

The Browser shows a separate preview search. Direct console searches bypass our gateway.

## 2. Run the application · 45 seconds

Show the starting counters in **Live monitor**. In Catalog Demo select **All four searches** and click **Run selected searches** once. Watch rows arrive as searches finish. Compare one returned ID with Pinecone. The rehearsal returned r000, r031 and r030 among the first matches. Their order can vary.

> This is a separate application. It sends the same four-number vector for four fictional users. Top K is the maximum number of matches requested. The gateway forwards each search to Pinecone and returns the matches to the application. PineScope records the application, user, namespace, search size, result count and timing. The live feed excludes the key, vector and document IDs.

## 3. Explain the decisions · 90 seconds

Check for four new rows with one per user. If the starting counters are 4 searches and 3 flags, expect 8 searches and 6 flags after another successful batch with the same decisions. Count the new rows separately. Open each by its timestamp and close the details before selecting the next.

| User | What to point out | What to say |
| --- | --- | --- |
| control | 5 matches, no warning | Five results are typical for this user and the namespace is allowed. |
| wide | 50 matches, no filter | The broad-search rule starts at 50 unfiltered results requested. That can trigger review even when the volume is normal for this person. |
| limited | 5 matches, high policy warning | This is the same size as the control. The application policy allows this user to search a different namespace. Pinecone returned the data and our tool flagged the violation for review. |
| volume | 40 matches, high behavioral warning | The usual median is two per request. Forty is twenty times that level. This is below the broad-search cutoff, so personal history makes the difference. |

> The dashboard receives a live update after each completed search. A rule can flag a request independently of the account's daily behavioral score. We compare activity with the user's history, peers and collection. The history is simulated over 14 days. This short run demonstrates a daily spike. Trend and persistence need observations across days.

Read the current scores from the screen. The first verified volume score was 6.549 against 6. Repeated searches contribute to the same account-day and can change the scores.

## 4. Investigate and close · 45 seconds

Click **View graph → volume**. Trace the user through **catalog-demo** to the query and help collection. Point to the evidence row, time and returned count. The graph is a snapshot of successful activity grouped by account and day. Use the live rows for per-request policy warnings. Select **Restore previous audit** and return to **Live monitor** for new activity.

> I would check whether the user had an approved bulk export and whether the application's namespace permissions are correct. PineScope gives the owner the evidence to investigate. It monitors routed searches and does not block them.

If the connection fails, show the [verified rehearsal](../results/live-monitor/report.md) as a recorded result. The four controlled cases demonstrate the workflow. They do not establish general detection accuracy.
