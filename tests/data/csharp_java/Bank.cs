using System;
using System.Collections.Generic;
using System.Linq;
namespace Bank.Core
{
    public enum TxKind { Deposit, Withdraw, Transfer }
    public class InsufficientFundsException : Exception
    {
        public decimal Needed { get; }
        public InsufficientFundsException(decimal needed) : base($"Insufficient funds: need {needed:F2} more") { Needed = needed; }
    }
    public class Tx { public TxKind Kind { get; set; } public decimal Amount { get; set; } public string Memo { get; set; } = ""; }
    public abstract class Account
    {
        private static int nextId = 100;
        protected readonly List<Tx> history = new List<Tx>();
        public int Id { get; }
        public string Owner { get; private set; }
        public decimal Balance { get; protected set; }
        protected Account(string owner, decimal opening) { Id = nextId++; Owner = owner; Balance = opening; }
        public virtual void Deposit(decimal amount) { if (amount <= 0) throw new ArgumentOutOfRangeException(nameof(amount)); Balance += amount; history.Add(new Tx { Kind = TxKind.Deposit, Amount = amount }); }
        public virtual void Withdraw(decimal amount, string memo = "cash") { if (amount > Balance) throw new InsufficientFundsException(amount - Balance); Balance -= amount; history.Add(new Tx { Kind = TxKind.Withdraw, Amount = amount, Memo = memo }); }
        public abstract decimal MonthEnd();
        public IEnumerable<Tx> History => history;
        public override string ToString() => $"#{Id} {Owner,-8} {Balance,10:N2}";
    }
    public sealed class Savings : Account
    {
        private readonly decimal rate;
        public Savings(string owner, decimal opening, decimal rate) : base(owner, opening) { this.rate = rate; }
        public override decimal MonthEnd() { var i = Math.Round(Balance * rate / 12m, 2); if (i > 0) Deposit(i); return i; }
    }
    public sealed class Checking : Account
    {
        public Checking(string owner) : base(owner, 0m) { }
        public override void Withdraw(decimal amount, string memo) { base.Withdraw(amount + 0.25m, memo); }
        public override decimal MonthEnd() => 0m;
    }
    public static class Program
    {
        public static void Main(string[] args)
        {
            var accounts = new List<Account> { new Savings("Ann", 1200.50m, 0.05m), new Checking("Bob") };
            accounts[1].Deposit(80);
            accounts[1].Withdraw(20.10m, "food");
            foreach (var a in accounts) { Console.WriteLine(a); Console.WriteLine(a.MonthEnd()); }
            try { accounts[1].Withdraw(5000m, "car"); }
            catch (InsufficientFundsException e) when (e.Needed > 100) { Console.WriteLine(e.Message); }
            try { accounts[0].Deposit(-1); } catch (ArgumentOutOfRangeException e) { Console.WriteLine(e.Message); }
            var total = 0m;
            foreach (var a in accounts) total += a.Balance;
            Console.WriteLine(total);
            foreach (var t in accounts[1].History) Console.WriteLine($"{t.Kind} {t.Amount} '{t.Memo}'");
        }
    }
}
