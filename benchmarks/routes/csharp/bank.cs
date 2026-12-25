using System;
using System.Collections.Generic;

class InsufficientFundsException : Exception
{
    public InsufficientFundsException(string message) : base(message) { }
}

class Account
{
    private readonly List<int> history = new List<int>();

    public string Owner { get; }
    public int Balance { get; private set; }
    public int HistoryCount => history.Count;

    public Account(string owner, int balance)
    {
        Owner = owner;
        Balance = balance;
    }

    public void Deposit(int amount)
    {
        if (amount <= 0) throw new InvalidOperationException("amount must be positive");
        Balance += amount;
        history.Add(amount);
    }

    public void Withdraw(int amount)
    {
        if (amount > Balance)
            throw new InsufficientFundsException($"{Owner} needs {amount - Balance} more");
        Balance -= amount;
        history.Add(-amount);
    }
}

class Program
{
    static void Main()
    {
        var ann = new Account("Ann", 50);
        ann.Deposit(25);
        ann.Withdraw(60);
        try { ann.Withdraw(100); }
        catch (InsufficientFundsException e) { Console.WriteLine("refused: " + e.Message); }
        try { ann.Deposit(-1); }
        catch (InvalidOperationException e) { Console.WriteLine("invalid: " + e.Message); }
        Console.WriteLine($"{ann.Owner} {ann.Balance} {ann.HistoryCount}");
    }
}
