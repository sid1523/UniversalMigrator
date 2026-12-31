import java.util.ArrayList;
import java.util.Objects;

public class BillingApp {
    public static int computeTotal(int[] cents, int taxPct) {
        int sum = 0;
        for (int c : cents) {
            sum += Math.max(0, c);
        }
        return sum + (sum * taxPct) / 100;
    }

    public static void main(String[] args) {
        ArrayList<Integer> items = new ArrayList<>();
        items.add(100);
        items.add(250);
        items.add(-10);
        int[] arr = new int[items.size()];
        for (int i = 0; i < items.size(); i++) {
            arr[i] = items.get(i);
        }
        StringBuilder sb = new StringBuilder();
        sb.append("total=").append(computeTotal(arr, 10));
        sb.append(",ok=").append(Objects.equals("USD", "USD"));
        System.out.println(sb.toString());
    }
}
